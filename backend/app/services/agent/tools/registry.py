"""SA-65 : registre des outils de l'agent et exécution d'un appel.

execute() ne lève jamais d'exception vers l'agent : il renvoie toujours un ToolResult
avec un statut du contrat (OK, NOT_FOUND, INVALID_ARGUMENTS, FORBIDDEN, UNAVAILABLE…).
Une ACTION n'est exécutée qu'avec confirmed=True, donné par la couche SA-63 (actions.py).
"""
import logging
from functools import lru_cache

from pydantic import ValidationError

from app.services.agent.tools.catalog_api import CatalogApi, CatalogApiError
from app.services.agent.tools.consultation import OUTILS_CONSULTATION, Outil
from app.services.agent.tools.contract import ToolCall, ToolDefinition, ToolKind, ToolResult, ToolStatus

logger = logging.getLogger("smartcampus.agent")


def _message_validation(exc: ValidationError) -> str:
    erreurs = []
    for e in exc.errors():
        champ = ".".join(str(x) for x in e.get("loc", ())) or "arguments"
        erreurs.append(f"{champ} : {e.get('msg')}")
    return "Arguments invalides — " + " ; ".join(erreurs)


class ToolRegistry:
    def __init__(self, api: CatalogApi, outils: list[Outil] | None = None):
        self.api = api
        self._outils = {o.name: o for o in (outils if outils is not None else OUTILS_CONSULTATION)}

    def definitions(self) -> list[ToolDefinition]:
        return [
            ToolDefinition(
                name=o.name,
                description=o.description,
                kind=o.kind,
                requires_auth=o.requires_auth,
                requires_confirmation=o.requires_confirmation,
                input_schema=o.entree.model_json_schema(),
            )
            for o in self._outils.values()
        ]

    def outil(self, name: str) -> Outil | None:
        return self._outils.get(name)

    def execute(self, call: ToolCall, *, confirmed: bool = False) -> ToolResult:
        """confirmed=True est réservé à la couche de sécurité SA-63 (après un « oui » explicite du
        candidat). La route publique POST /agent/tools/call ne le passe jamais : une ACTION n'y
        est jamais exécutée."""
        outil = self._outils.get(call.tool)
        if outil is None:
            return ToolResult(call_id=call.call_id, status=ToolStatus.INVALID_ARGUMENTS, error=f"Outil inconnu : {call.tool}.")
        if outil.requires_auth and call.user_role == "anonyme":
            return ToolResult(call_id=call.call_id, status=ToolStatus.FORBIDDEN, error="Connexion requise pour cet outil.")
        if outil.kind == ToolKind.ACTION and not confirmed:
            # Toute ACTION exige la confirmation explicite du candidat (SA-63), même si elle l'oubliait.
            return ToolResult(call_id=call.call_id, status=ToolStatus.NEEDS_CONFIRMATION, error="Confirmation du candidat requise.")
        try:
            arguments = outil.entree.model_validate(call.arguments)
        except ValidationError as exc:
            return ToolResult(call_id=call.call_id, status=ToolStatus.INVALID_ARGUMENTS, error=_message_validation(exc))
        try:
            data, sources = outil.fonction(self.api, arguments)
        except CatalogApiError as exc:
            return ToolResult(call_id=call.call_id, status=_statut_http(exc.status_code), error=exc.detail or "Erreur de l'API.")
        except Exception:  # noqa: BLE001 — l'agent doit toujours recevoir un ToolResult
            logger.exception("Échec inattendu de l'outil %s", call.tool)
            return ToolResult(call_id=call.call_id, status=ToolStatus.UNAVAILABLE, error="Erreur interne de l'outil.")
        return ToolResult(call_id=call.call_id, status=ToolStatus.OK, data=data, sources=sources)


def _statut_http(code: int | None) -> ToolStatus:
    if code == 404:
        return ToolStatus.NOT_FOUND
    if code in (400, 422):
        return ToolStatus.INVALID_ARGUMENTS
    if code in (401, 403):
        return ToolStatus.FORBIDDEN
    return ToolStatus.UNAVAILABLE


@lru_cache
def get_tool_registry() -> ToolRegistry:
    """Dépendance FastAPI : un seul registre (et un seul client HTTP) pour le processus."""
    from app.core.config import get_settings

    return ToolRegistry(CatalogApi(get_settings().agent_catalog_api_url))
