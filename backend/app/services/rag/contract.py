"""Contrats RAG : 6.4 (résultat de recherche SA-53 → SA-54) et 6.5 (réponse sourcée SA-55).

Formats du document V1 d'Islem, complétés par la proposition SD (title, establishment_code
dans les sources, et status ANSWERED / NO_RELIABLE_SOURCE). À valider en réunion 2.
"""
from enum import Enum

from pydantic import BaseModel, Field

from app.schemas.llm import Language


class Passage(BaseModel):
    """Un passage retrouvé par la recherche (élément de « results », contrat 6.4)."""

    chunk_id: str
    document_id: str
    content: str
    source_url: str | None = None
    page_start: int | None = None
    page_end: int | None = None
    establishment_code: str | None = None
    formation_id: str | None = None
    title: str | None = None  # proposition SD : titre lisible du document
    score: float = Field(description="Score technique de recherche, pas une probabilité de vérité")
    rerank_score: float | None = Field(None, description="Note du Cross-Encoder (moteurs « avance » et « corpus »)")


class SearchResult(BaseModel):
    """Résultat de recherche (contrat 6.4)."""

    query: str
    results: list[Passage]


class SearchQuery(BaseModel):
    """Entrée de POST /rag/search (SA-53)."""

    query: str = Field(min_length=1, max_length=600)
    establishment_code: str | None = Field(None, max_length=10, description="Filtre optionnel : IIT, ISB, ISA, 2i2s")
    formation_id: str | None = Field(None, max_length=100, description="Filtre optionnel")
    top_k: int = Field(5, ge=1, le=20)


class RagStatus(str, Enum):
    ANSWERED = "ANSWERED"
    NO_RELIABLE_SOURCE = "NO_RELIABLE_SOURCE"


class Source(BaseModel):
    """Source citée dans la réponse (contrat 6.5 + title / establishment_code)."""

    document_id: str
    chunk_id: str
    title: str | None = None
    establishment_code: str | None = None
    source_url: str | None = None
    page_start: int | None = None
    page_end: int | None = None


class RagQuestion(BaseModel):
    question: str = Field(min_length=1, max_length=600)
    language: Language = "fr"
    establishment_code: str | None = Field(None, max_length=10, description="Filtre optionnel : IIT, ISB, ISA, 2i2s")
    formation_id: str | None = Field(None, max_length=100, description="Filtre optionnel")


class RagAnswer(BaseModel):
    """Réponse sourcée (contrat 6.5 complété)."""

    status: RagStatus
    answer: str
    sources: list[Source]
    needs_human_review: bool
    language: str
    retriever: str = Field(description="simulated (données de test) ou le moteur réel SA-53")
    generation_mode: str | None = Field(None, description="Mode renvoyé par le service LLM (/generate)")
