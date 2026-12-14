"""SA-65 : accès en lecture aux API du catalogue de Marwen (SA-20 / SA-21).

Les outils réutilisent les API existantes au lieu de relire la base : mêmes règles,
mêmes filtres, mêmes erreurs. Le client est injectable pour les tests.
"""
from typing import Any

import httpx


class CatalogApiError(Exception):
    def __init__(self, status_code: int | None, detail: str):
        super().__init__(detail)
        self.status_code = status_code  # None = API injoignable
        self.detail = detail


class CatalogApi:
    def __init__(self, base_url: str, timeout: float = 10.0, transport: httpx.BaseTransport | None = None):
        self._client = httpx.Client(base_url=base_url.rstrip("/"), timeout=timeout, transport=transport)

    def get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        propres = {k: v for k, v in (params or {}).items() if v is not None}
        try:
            response = self._client.get(path, params=propres)
        except httpx.HTTPError as exc:
            raise CatalogApiError(None, "API du catalogue injoignable.") from exc
        if response.status_code >= 400:
            try:
                detail = response.json().get("detail", "")
            except ValueError:
                detail = ""
            raise CatalogApiError(response.status_code, detail if isinstance(detail, str) else "Requête refusée.")
        try:
            return response.json()
        except ValueError as exc:
            raise CatalogApiError(None, "Réponse invalide de l'API du catalogue.") from exc
