"""SA-55 : réponse avec sources.

question → recherche (SA-53, simulée pour l'instant) → sélection et contexte (SA-54)
→ génération (/generate du service LLM) → réponse + sources (contrat 6.5).

Règles (document V1, 6.5 et 11) : réponse fondée uniquement sur les passages retrouvés,
sources affichées, aucune invention ; sans source fiable → message de vérification
administrative et needs_human_review = true.
"""
from app.schemas.llm import Language
from app.services.llm.base import LLMClient
from app.services.rag.context import construire_contexte, selectionner_passages
from app.services.rag.contract import Passage, RagAnswer, RagStatus, Source
from app.services.rag.retriever import Retriever

SANS_SOURCE = {
    "fr": "Je ne dispose pas d'une information vérifiée sur ce point. Merci de vérifier auprès de l'administration de l'établissement.",
    "en": "I don't have verified information on this point. Please check with the institution's administration.",
    "arabizi": "Ma 3andich ma3louma mwatha9a 3al so2al hedha. Thabet m3a l'administration mta3 l'établissement.",
}
# Modes de /generate qui signifient « pas de réponse fondée sur le contexte »
MODES_SANS_REPONSE = {"missing_context", "periodic_fee_requires_retrieval", "controlled_arabizi_limited"}
# RC8.1 (OB) : les garde-fous renvoient status="success" avec un message « information absente ».
PREFIXE_GARDE_FOU = "guardrail_"
# Textes « information absente » du service LLM (UNKNOWN dans api.py) : jamais une réponse sourcée.
REPONSES_SANS_INFO = {
    "Je ne dispose pas de cette information dans le contexte fourni.",
    "I do not have that information in the provided context.",
    "Ma 3andich ma3louma suffisante fel contexte.",
}


def _sans_reponse(status: str, mode: str | None, reponse: str) -> bool:
    mode = mode or ""
    return (
        status != "success"
        or mode in MODES_SANS_REPONSE
        or mode.startswith(PREFIXE_GARDE_FOU)
        or not reponse.strip()
        or reponse.strip() in REPONSES_SANS_INFO
    )


def _source(p: Passage) -> Source:
    return Source(
        document_id=p.document_id,
        chunk_id=p.chunk_id,
        title=p.title,
        establishment_code=p.establishment_code,
        source_url=p.source_url,
        page_start=p.page_start,
        page_end=p.page_end,
    )


def repondre(
    question: str,
    language: Language,
    retriever: Retriever,
    llm: LLMClient,
    establishment_code: str | None = None,
    formation_id: str | None = None,
) -> RagAnswer:
    """Les erreurs du service LLM (LLMUnavailableError / LLMBadResponseError) remontent à la route."""

    def sans_source(mode: str | None = None) -> RagAnswer:
        return RagAnswer(
            status=RagStatus.NO_RELIABLE_SOURCE,
            answer=SANS_SOURCE[language],
            sources=[],
            needs_human_review=True,
            language=language,
            retriever=retriever.name,
            generation_mode=mode,
        )

    resultats = retriever.search(question, establishment_code=establishment_code, formation_id=formation_id)
    passages = selectionner_passages(resultats.results, deja_classes=getattr(retriever, "classement_final", False))
    if not passages:
        return sans_source()  # rien de pertinent : le LLM n'est pas appelé

    contexte, utilises = construire_contexte(passages)
    generation = llm.generate(question, contexte, language)
    if _sans_reponse(generation.status, generation.mode, generation.response):
        return sans_source(generation.mode)

    return RagAnswer(
        status=RagStatus.ANSWERED,
        answer=generation.response.strip(),
        sources=[_source(p) for p in utilises],
        needs_human_review=False,
        language=language,
        retriever=retriever.name,
        generation_mode=generation.mode,
    )
