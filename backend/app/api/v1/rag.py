"""SA-55 : API de réponse avec sources ; SA-53 : recherche de passages.

POST /rag/answer : {"question", "language", "establishment_code"?, "formation_id"?}
→ {"status", "answer", "sources", "needs_human_review", "language", "retriever", "generation_mode"}
POST /rag/search : {"query", "establishment_code"?, "formation_id"?, "top_k"?}
→ {"query", "results": [passages, contrat 6.4]}  (documents publiés et publics uniquement)
"""
from fastapi import APIRouter, Depends, HTTPException, status

from app.services.llm import LLMBadResponseError, LLMClient, LLMUnavailableError, get_llm_client
from app.services.rag.contract import RagAnswer, RagQuestion, SearchQuery, SearchResult
from app.services.rag.retriever import Retriever, get_retriever
from app.services.rag.service import repondre
from app.services.rag.vector_retriever import RechercheIndisponible

router = APIRouter(prefix="/rag", tags=["RAG — recherche et réponse avec sources (SA-53 / SA-54 / SA-55)"])


@router.post("/answer", response_model=RagAnswer)
def answer(
    payload: RagQuestion,
    retriever: Retriever = Depends(get_retriever),
    llm: LLMClient = Depends(get_llm_client),
):
    """Répond à une question à partir des documents retrouvés, avec leurs sources."""
    try:
        return repondre(
            payload.question,
            payload.language,
            retriever,
            llm,
            establishment_code=payload.establishment_code,
            formation_id=payload.formation_id,
        )
    except LLMUnavailableError as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, f"Assistant indisponible : {exc}") from exc
    except LLMBadResponseError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"Erreur de l'assistant : {exc}") from exc
    except RechercheIndisponible as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, f"Recherche documentaire indisponible : {exc}") from exc


@router.post("/search", response_model=SearchResult)
def search(payload: SearchQuery, retriever: Retriever = Depends(get_retriever)):
    """SA-53 : passages les plus pertinents pour la question (sans génération de réponse)."""
    try:
        return retriever.search(
            payload.query,
            establishment_code=payload.establishment_code,
            formation_id=payload.formation_id,
            top_k=payload.top_k,
        )
    except RechercheIndisponible as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, f"Recherche documentaire indisponible : {exc}") from exc
