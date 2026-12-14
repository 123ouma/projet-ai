"""SA-63 (SD) : sécuriser l'exécution des actions de l'agent.

Une ACTION (inscription, confirmer / annuler / reporter un rendez-vous) modifie des données :
elle n'est JAMAIS exécutée directement. Règles :
1. l'action doit exister dans le ToolRegistry (type ACTION) et être déclarée pour l'intention ;
2. connexion obligatoire si l'outil l'exige (rôle « anonyme » refusé, prêt pour SA-28) ;
3. arguments validés AVANT de demander la confirmation, puis figés : le « oui » confirme
   exactement ce qui a été résumé au candidat ;
4. confirmation explicite (« oui », « je confirme », « ey »…) dans les 5 minutes, une seule
   action en attente par session, exécutée une seule fois (call_id = action_id) ;
5. « non » annule ; tout autre message rappelle la question sans rien exécuter ;
6. chaque étape est journalisée (logger « smartcampus.agent.audit ») sans les valeurs des arguments.
Aucune API d'action n'existe encore dans le projet : ACTIONS_PAR_INTENTION est vide et l'agent
répond que l'action n'est pas disponible en ligne. Il suffira d'y déclarer les outils quand les
API de rendez-vous / d'inscription seront livrées.
"""
import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from uuid import uuid4

from pydantic import ValidationError

from .state import AgentState
from .tool_selector import _mots
from .tools.contract import ToolCall, ToolKind, ToolStatus
from .tools.registry import ToolRegistry

audit = logging.getLogger("smartcampus.agent.audit")

DUREE_CONFIRMATION = timedelta(minutes=5)

OUI = {"oui", "yes", "ey", "eyh", "eyy", "aya", "na3am", "confirme", "confirmer", "confirm", "nconfirmi", "valide", "ok"}
NON = {"non", "no", "la", "le", "lela", "annule", "stop", "laa"}
MOTS_NEUTRES = {"je", "j", "i", "c", "est", "bon", "merci", "s", "il", "vous", "plait", "please", "w", "d", "accord"}

SUFFIXE = {
    "fr": "Confirmez-vous ? Répondez « oui » ou « non ».",
    "en": "Do you confirm? Answer \"yes\" or \"no\".",
    "arabizi": "Tconfirmi ? Jawb « ey » wala « le ».",
}
TEXTES = {
    "fr": {
        "indisponible": "Cette action n'est pas encore disponible en ligne. Contactez l'administration de l'établissement.",
        "connexion": "Vous devez être connecté(e) pour effectuer cette action.",
        "precisions": "Il me manque des informations pour préparer cette action. Pouvez-vous préciser ?",
        "fait": "C'est fait : l'action a été effectuée.",
        "echec": "L'action n'a pas pu être effectuée. Rien n'a été modifié. Réessayez plus tard ou contactez l'administration.",
        "annulee": "D'accord, l'action est annulée. Rien n'a été modifié.",
        "expiree": "La demande de confirmation a expiré : rien n'a été modifié. Refaites votre demande si besoin.",
    },
    "en": {
        "indisponible": "This action is not available online yet. Please contact the institution's administration.",
        "connexion": "You must be logged in to perform this action.",
        "precisions": "Some information is missing to prepare this action. Could you give more details?",
        "fait": "Done: the action has been completed.",
        "echec": "The action could not be completed. Nothing was changed. Try again later or contact the administration.",
        "annulee": "OK, the action is cancelled. Nothing was changed.",
        "expiree": "The confirmation request expired: nothing was changed. Please ask again if needed.",
    },
    "arabizi": {
        "indisponible": "El action hedhi mazelet mech disponible online. Thabet m3a l'administration mta3 l'établissement.",
        "connexion": "Lazem tconnecti bech ta3mel el action hedhi.",
        "precisions": "Tna9esni ma3loumet bech n7adher el action. Tnajem tfassarli akther ?",
        "fait": "Tamm : el action t3amlet.",
        "echec": "El action ma t3amletch. Ma tbadel chay. 3awed ba3d wala thabet m3a l'administration.",
        "annulee": "Behi, el action tnaj7et el annulation mte3ha. Ma tbadel chay.",
        "expiree": "Wa9t el confirmation fet : ma tbadel chay. 3awed talbek ken t7eb.",
    },
}


@dataclass(frozen=True)
class ActionSpec:
    """Lien intention -> outil ACTION, et lecture des arguments dans le message (sans deviner)."""

    tool: str
    extraire: Callable[[AgentState], dict | None]


# À compléter quand les API existeront, ex. "cancel": ActionSpec("cancel_appointment", lire_rdv)
ACTIONS_PAR_INTENTION: dict[str, ActionSpec] = {}


@dataclass
class ActionEnAttente:
    action_id: str
    session_id: str
    tool: str
    arguments: dict
    user_role: str
    resume: str
    expire_le: datetime


@dataclass
class ActionsEnAttente:
    """Une action en attente par session (mémoire du processus, comme la mémoire SA-26 par défaut)."""

    horloge: Callable[[], datetime] = field(default=lambda: datetime.now(UTC))
    _actions: dict[str, ActionEnAttente] = field(default_factory=dict)
    _verrou: threading.Lock = field(default_factory=threading.Lock)

    def lire(self, session_id: str) -> ActionEnAttente | None:
        with self._verrou:
            return self._actions.get(session_id)

    def mettre(self, action: ActionEnAttente) -> None:
        with self._verrou:
            self._actions[action.session_id] = action

    def retirer(self, session_id: str) -> ActionEnAttente | None:
        """Retire et renvoie l'action : deux « oui » simultanés ne l'exécutent qu'une fois."""
        with self._verrou:
            return self._actions.pop(session_id, None)


@lru_cache
def get_actions_en_attente() -> ActionsEnAttente:
    return ActionsEnAttente()


def reponse_oui_non(message: str) -> str | None:
    """« oui » / « non » explicites et courts seulement (« oui mais demain » n'est pas un oui)."""
    mots = [m for m in _mots(message) if m not in MOTS_NEUTRES]
    if not mots or len(mots) > 2:
        return None
    if set(mots) <= OUI:
        return "oui"
    if set(mots) <= NON:
        return "non"
    return None


def attend_confirmation(history: list[dict]) -> bool:
    for m in reversed(history or []):
        if m.get("role") == "assistant":
            return any((m.get("content") or "").endswith(s) for s in SUFFIXE.values())
    return False


def router_confirmation(understanding: dict, history: list[dict], message: str) -> dict:
    """Un « oui » / « non » juste après une demande de confirmation va au nœud action,
    quelle que soit l'intention lue par le LLM (« oui » seul est souvent « unclear »)."""
    if attend_confirmation(history) and reponse_oui_non(message):
        return {**understanding, "intent": "confirm"}
    return understanding


def _journal(evenement: str, action: ActionEnAttente | None = None, **extra) -> None:
    infos = {"event": evenement, **extra}
    if action:
        infos.update(action_id=action.action_id, session_id=action.session_id, tool=action.tool,
                     user_role=action.user_role, arguments=sorted(action.arguments))
    audit.info("agent_action %s", infos)


def build_action_handler(
    registry: ToolRegistry,
    en_attente: ActionsEnAttente,
    user_role: str = "anonyme",
    actions: dict[str, ActionSpec] | None = None,
) -> Callable[[AgentState], dict]:
    specs = ACTIONS_PAR_INTENTION if actions is None else actions

    def reponse(texte: str, confirmation: bool = False, revue: bool = True, appels: list | None = None,
                resultats: list | None = None) -> dict:
        return {"answer": texte, "needs_confirmation": confirmation, "needs_human_review": revue,
                "sources": [], "tool_calls": appels or [], "tool_results": resultats or []}

    def traiter(state: AgentState) -> dict:
        langue = state.get("language") if state.get("language") in TEXTES else "fr"
        t = TEXTES[langue]
        session_id = state.get("session_id", "")
        maintenant = en_attente.horloge()

        # 1) Une action attend déjà une réponse dans cette session
        attente = en_attente.lire(session_id)
        if attente is not None:
            choix = reponse_oui_non(state.get("message", ""))
            if attente.expire_le <= maintenant:
                en_attente.retirer(session_id)
                _journal("expiree", attente)
                return reponse(t["expiree"])
            if choix == "non":
                en_attente.retirer(session_id)
                _journal("annulee_par_candidat", attente)
                return reponse(t["annulee"], revue=False)
            if choix == "oui":
                action = en_attente.retirer(session_id)
                if action is None:  # déjà traitée par une requête simultanée
                    return reponse(t["annulee"], revue=False)
                appel = ToolCall(call_id=action.action_id, tool=action.tool, arguments=action.arguments,
                                 session_id=action.session_id, user_role=action.user_role)
                resultat = registry.execute(appel, confirmed=True)
                _journal("executee" if resultat.status == ToolStatus.OK else "echec", action,
                         status=resultat.status.value)
                ok = resultat.status == ToolStatus.OK
                return reponse(t["fait"] if ok else t["echec"], revue=not ok,
                               appels=[{"tool": action.tool, "arguments": action.arguments}],
                               resultats=[resultat.model_dump(mode="json")])
            # autre message : on rappelle la question, rien n'est exécuté
            return reponse(f"{attente.resume}\n{SUFFIXE[langue]}", confirmation=True, revue=False)

        # 2) Nouvelle demande d'action
        spec = specs.get(state.get("intent", ""))
        outil = registry.outil(spec.tool) if spec else None
        if spec is None or outil is None or outil.kind != ToolKind.ACTION:
            _journal("indisponible", intent=state.get("intent"))
            return reponse(t["indisponible"])
        if outil.requires_auth and user_role == "anonyme":
            _journal("refusee_non_connecte", intent=state.get("intent"), tool=spec.tool)
            return reponse(t["connexion"])
        arguments = spec.extraire(state)
        if arguments is None:
            return reponse(t["precisions"], revue=False)
        try:
            valides = outil.entree.model_validate(arguments)
        except ValidationError:
            return reponse(t["precisions"], revue=False)
        arguments = valides.model_dump(mode="json", exclude_none=True)
        resume = outil.resume(valides, langue) if outil.resume else outil.description
        action = ActionEnAttente(action_id=str(uuid4()), session_id=session_id, tool=spec.tool,
                                 arguments=arguments, user_role=user_role, resume=resume,
                                 expire_le=maintenant + DUREE_CONFIRMATION)
        en_attente.mettre(action)  # remplace une éventuelle action plus ancienne de la session
        _journal("confirmation_demandee", action)
        return reponse(f"{resume}\n{SUFFIXE[langue]}", confirmation=True, revue=False,
                       appels=[{"tool": spec.tool, "arguments": arguments}])

    return traiter
