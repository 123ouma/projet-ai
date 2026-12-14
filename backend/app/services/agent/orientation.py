"""SA-66 (SD) : parcours d'orientation personnalisé.

Sur plusieurs messages, l'agent construit le profil du candidat (niveau, domaine, budget,
établissement, préférence en ligne) à partir de ce qu'il a ÉCRIT, puis :
1. pose les questions qui manquent, une à la fois et chacune une seule fois
   (le candidat peut répondre « peu importe » : la question n'est pas reposée) ;
2. cherche avec les outils SA-65 (search_tarifs si budget, sinon search_formations) ;
3. garde les formations du domaine demandé, les classe (moins chères d'abord quand il y a
   un budget) et rappelle le profil utilisé.
Rien n'est deviné : un champ absent du message reste vide.
"""
import re
from collections.abc import Callable
from dataclasses import dataclass

from .state import AgentState
from .tool_executor import execute_tools
from .tool_selector import LIMITE_RESULTATS, _budget_valide, _mots, extraire_filtres
from .tool_policy import authorize_tool

# Même règle que le service LLM d'Oumayma (RC8.1, BUDGET_CUE) : un nombre n'est un budget
# que s'il est annoncé comme tel… ou s'il répond à la question « quel est votre budget ? ».
MOTS_BUDGET = re.compile(r"\b(?:budget|budgeti|max|maximum|plafond|afford)\b", re.I)
NOMBRE = re.compile(r"(?<![\w.,])(\d{1,3}(?:[   ]\d{3})+|\d{3,6})(?![\w.,]\d)")

QUESTIONS = {
    "niveau": {
        "fr": "Quel niveau cherchez-vous : licence, master, cycle ingénieur ou prépa ?",
        "en": "Which level are you looking for: bachelor, master, engineering or preparatory?",
        "arabizi": "Chnoua el niveau elli t7eb 3lih : licence, master, ingénieur wala prépa ?",
    },
    "domaine": {
        "fr": "Quel domaine vous intéresse ? Par exemple : informatique, gestion…",
        "en": "Which field interests you? For example: computer science, business…",
        "arabizi": "Chnoua el domaine elli y3ajbek ? Mathalan : informatique, gestion…",
    },
    "budget": {
        "fr": "Quel est votre budget maximum par an, en dinars ? (ou « peu importe »)",
        "en": "What is your maximum yearly budget, in dinars? (or \"any\")",
        "arabizi": "9addech el budget mte3ek el max fel 3am, bel dinar ? (wala « ma yhemmech »)",
    },
}
ORDRE_QUESTIONS = ("niveau", "domaine", "budget")
TOUTES_LES_QUESTIONS = {q: champ for champ, langues in QUESTIONS.items() for q in langues.values()}

PROFIL = {
    "fr": "Selon votre profil : {details}.",
    "en": "Based on your profile: {details}.",
    "arabizi": "7asb el profil mte3ek : {details}.",
}
BUDGET_TEXTE = {"fr": "budget ≤ {b} DT/an", "en": "budget ≤ {b} TND/year", "arabizi": "budget ≤ {b} DT fel 3am"}
AUCUN_DOMAINE = {
    "fr": "Aucune formation du domaine « {d} » ne correspond dans le catalogue.",
    "en": "No program in the field \"{d}\" matches in the catalogue.",
    "arabizi": "Ma fammech formation fel domaine « {d} » fel catalogue.",
}


@dataclass
class Profil:
    niveau: str | None = None
    domaine: str | None = None
    etablissement: str | None = None
    budget_dt: float | None = None
    online: bool | None = None


def _nombre(texte: str) -> float | None:
    trouves = {float(re.sub(r"\s", "", m)) for m in NOMBRE.findall(texte)}
    return trouves.pop() if len(trouves) == 1 else None


def _question_posee(contenu: str) -> str | None:
    return TOUTES_LES_QUESTIONS.get((contenu or "").strip())


def questions_posees(state: AgentState) -> set[str]:
    return {c for m in state.get("history", []) if m.get("role") == "assistant" if (c := _question_posee(m.get("content")))}


def derniere_question(state: AgentState) -> str | None:
    for m in reversed(state.get("history", [])):
        if m.get("role") == "assistant":
            return _question_posee(m.get("content"))
    return None


def construire_profil(state: AgentState) -> Profil:
    """Profil cumulé : messages précédents du candidat, puis le message actuel (le plus récent gagne)."""
    profil = Profil()
    question = None
    tours = [m for m in state.get("history", []) if m.get("role") in ("user", "assistant")]
    for m in tours:
        if m["role"] == "assistant":
            question = _question_posee(m.get("content"))
            continue
        _appliquer(profil, m.get("content") or "", question)
        question = None
    _appliquer(profil, " ".join(t for t in (state.get("message"), state.get("normalized_message")) if t), question)
    # Valeurs du LLM pour le message actuel (budget déjà filtré par le service RC8.1)
    if _budget_valide(state.get("budget_dt")):
        profil.budget_dt = float(state["budget_dt"])
    if state.get("online") is not None:
        profil.online = state["online"]
    return profil


def _appliquer(profil: Profil, texte: str, question: str | None) -> None:
    for champ, valeur in extraire_filtres({"message": texte}).items():
        setattr(profil, champ, valeur)
    if MOTS_BUDGET.search(texte) or question == "budget":
        if (b := _nombre(texte)) is not None:
            profil.budget_dt = b
    mots = set(_mots(texte))
    if mots & {"online", "ligne", "distance", "distanciel", "remote"}:
        profil.online = not (mots & {"pas", "not", "no", "ma", "mech"})
    elif mots & {"presentiel", "7odhouri", "7adhouri", "7oudhouri", "campus"}:
        profil.online = False


def prochaine_question(state: AgentState, profil: Profil) -> str | None:
    deja = questions_posees(state)
    manquants = {"niveau": profil.niveau, "domaine": profil.domaine, "budget": profil.budget_dt}
    for champ in ORDRE_QUESTIONS:
        if manquants[champ] is None and champ not in deja:
            return champ
    return None


def appel_outil(profil: Profil) -> dict | None:
    if profil.budget_dt is not None:
        tool = "search_tarifs"
        arguments = {"budget_max_dt": profil.budget_dt}
        for champ in ("etablissement", "niveau"):
            if getattr(profil, champ):
                arguments[champ] = getattr(profil, champ)
    else:
        tool = "search_formations"
        arguments = {c: getattr(profil, c) for c in ("etablissement", "niveau", "domaine") if getattr(profil, c)}
    arguments["limit"] = LIMITE_RESULTATS
    if not authorize_tool(tool).allowed:
        return None
    return {"tool": tool, "arguments": arguments}


def _du_domaine(formation: dict, domaine: str) -> bool:
    return domaine in " ".join(_mots(formation.get("domaine") or ""))


def personnaliser(resultat: dict, profil: Profil) -> dict:
    """Garde le domaine demandé (search_tarifs ne le filtre pas) et classe par prix croissant."""
    data = dict(resultat.get("data") or {})
    if "resultats" in data:
        lignes = data["resultats"]
        if profil.domaine:
            lignes = [r for r in lignes if _du_domaine(r["formation"], profil.domaine)]
        lignes = sorted(lignes, key=lambda r: ((r.get("tarif") or {}).get("total_annuel") is None,
                                               (r.get("tarif") or {}).get("total_annuel") or 0))
        retires = len(data["resultats"]) - len(lignes)
        data.update(resultats=lignes, total=max(data.get("total", 0) - retires, len(lignes)))
        codes = {r["formation"].get("etablissement") for r in lignes}
        sources = [s for s in resultat.get("sources", []) if s.get("establishment_code") in codes]
        return {**resultat, "data": data, "sources": sources}
    return resultat


def resume_profil(profil: Profil, langue: str) -> str:
    details = [x for x in (profil.niveau, profil.domaine, profil.etablissement) if x]
    if profil.budget_dt is not None:
        b = int(profil.budget_dt) if float(profil.budget_dt).is_integer() else profil.budget_dt
        details.append(BUDGET_TEXTE[langue].format(b=b))
    return PROFIL[langue].format(details=" · ".join(details)) if details else ""


def build_orientation(
    executor: Callable[[dict], dict],
    renderer: Callable[[AgentState, list[dict]], str],
):
    """Remplace read_tools pour l'intention « orientation » (même format de sortie)."""

    def orientation(state: AgentState) -> dict:
        langue = state.get("language", "fr") if state.get("language") in QUESTIONS["niveau"] else "fr"
        profil = construire_profil(state)

        champ = prochaine_question(state, profil)
        if champ is not None:
            return {"status": "NEEDS_INFO", "answer": QUESTIONS[champ][langue], "sources": [],
                    "tool_calls": [], "tool_results": []}

        appel = appel_outil(profil)
        calls = [appel] if appel else []
        results = execute_tools(calls, executor, session_id=state.get("session_id"))
        valides = [personnaliser(r, profil) for r in results if r.get("status") == "OK" and r.get("data") is not None]
        valides = [r for r in valides if r.get("sources")]
        base = {"tool_calls": calls, "tool_results": results,
                "sources": [s for r in valides for s in r["sources"]]}

        etat_rendu = {**state, "online": profil.online}
        answer = renderer(etat_rendu, valides) if valides else ""
        if not answer:
            if profil.domaine and any(r.get("status") == "OK" for r in results):
                return {**base, "status": "NEEDS_INFO", "answer": AUCUN_DOMAINE[langue].format(d=profil.domaine)}
            return {**base, "status": "NOT_FOUND", "answer": ""}
        resume = resume_profil(profil, langue)
        return {**base, "status": "OK", "answer": f"{resume}\n{answer}" if resume else answer}

    return orientation


def continue_orientation(understanding: dict, state: AgentState, message: str = "") -> dict:
    """Une réponse courte à une question du parcours (« informatique », « peu importe ») reste dans
    le parcours, même si le LLM la classe « unclear ». Une vraie question (« Quelles sont les
    conditions d'admission ? ») classée « information » n'est PAS détournée : seulement 3 mots max."""
    if not derniere_question(state):
        return understanding
    intent = understanding.get("intent")
    if intent == "unclear" or (intent == "information" and len(_mots(message)) <= 3):
        return {**understanding, "intent": "orientation"}
    return understanding
