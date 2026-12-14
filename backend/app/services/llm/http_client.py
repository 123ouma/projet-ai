"""SA-36 : client HTTP vers le service LLM local d'Oumayma (RC3, Ollama + FastAPI).

Contrat du service (llm_service_final/, port 8001 par défaut) :
  GET  /health      → état du service et disponibilité du modèle Ollama
  POST /understand  → intent, budget_dt, online, normalized_message (NLU)
  POST /generate    → réponse finale à partir d'un contexte (RAG, SA-54)
La clé X-API-Key est optionnelle : envoyée seulement si LLM_API_KEY est définie.
"""
import logging

import httpx
from pydantic import ValidationError

from app.schemas.llm import GenerateOut, Language, LLMHealthOut, UnderstandOut
from app.services.llm.base import LLMBadResponseError, LLMClient, LLMUnavailableError

logger = logging.getLogger("smartcampus.llm")

# Le service RC3 renvoie "running" ; l'ancien service SA-34 renvoyait "ok".
STATUTS_PRETS = {"running", "ok"}


class HttpLLMClient(LLMClient):
    def __init__(
        self,
        base_url: str,
        api_key: str | None = None,
        timeout: float = 120.0,
        transport: httpx.BaseTransport | None = None,  # injecté dans les tests
    ):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self._client = httpx.Client(base_url=self.base_url, timeout=timeout, transport=transport)

    def _headers(self) -> dict[str, str]:
        return {"X-API-Key": self.api_key} if self.api_key else {}

    def _post(self, path: str, payload: dict, action: str) -> dict:
        try:
            response = self._client.post(path, json=payload, headers=self._headers())
        except httpx.TimeoutException as exc:
            raise LLMUnavailableError("Le service LLM n'a pas répondu à temps.") from exc
        except httpx.HTTPError as exc:
            raise LLMUnavailableError("Le service LLM est injoignable.") from exc

        if response.status_code in (401, 403):
            # Ne jamais journaliser la clé elle-même
            logger.error("Clé X-API-Key refusée par le service LLM (HTTP %s).", response.status_code)
            raise LLMBadResponseError("Le service LLM refuse la clé API du backend.")
        if response.status_code == 503:
            raise LLMUnavailableError("Le service LLM n'est pas prêt (modèle ou Ollama indisponible).")
        if response.status_code >= 400:
            logger.warning("Le service LLM a répondu HTTP %s sur %s.", response.status_code, path)
            raise LLMBadResponseError(f"Le service LLM n'a pas pu {action}.")
        try:
            return response.json()
        except ValueError as exc:
            raise LLMBadResponseError("Réponse du service LLM invalide.") from exc

    def understand(
        self, message: str, language: Language, history: list[dict[str, str]] | None = None
    ) -> UnderstandOut:
        payload: dict = {"message": message, "language": language}
        if history:  # SA-37 : champ optionnel ; ignoré par le service RC3 (pas de mémoire côté service)
            payload["history"] = history
        data = self._post("/understand", payload, "analyser le message")
        try:
            return UnderstandOut.model_validate(data)
        except ValidationError as exc:
            raise LLMBadResponseError("Réponse du service LLM invalide.") from exc

    def generate(self, question: str, context: str, language: Language) -> GenerateOut:
        payload = {"question": question, "context": context, "language": language}
        data = self._post("/generate", payload, "générer la réponse")
        try:
            return GenerateOut.model_validate(data)
        except ValidationError as exc:
            raise LLMBadResponseError("Réponse du service LLM invalide.") from exc

    def health(self) -> LLMHealthOut:
        try:
            response = self._client.get("/health", timeout=5.0)
            response.raise_for_status()
            data = response.json()
        except (httpx.HTTPError, ValueError):
            return LLMHealthOut(reachable=False)
        statut = data.get("status")
        return LLMHealthOut(
            reachable=statut in STATUTS_PRETS,  # "model_missing" = service lancé mais modèle absent
            status=statut,
            model=data.get("model"),
            mock=bool(data.get("mock", False)),
        )
