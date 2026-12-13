"""SA-55 : API de réponse avec sources.

POST /rag/answer : {"question", "language", "establishment_code"?, "formation_id"?}
→ {"status", "answer", "sources", "needs_human_review", "language", "retriever", "generation_mode"}
"""
from fastapi import APIRouter, Depends, HTTPException, status

from app.services.llm import LLMBadResponseError, LLMClient, LLMUnavailableError, get_llm_client
from app.services.rag.contract import RagAnswer, RagQuestion
from app.services.rag.retriever import Retriever, get_retriever
from app.services.rag.service import repondre

router = APIRouter(prefix="/rag", tags=["RAG — réponse avec sources (SA-54 / SA-55)"])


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
