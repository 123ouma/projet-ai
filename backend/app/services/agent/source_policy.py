from .agent_config import get_config_store


def authorize_source(document_id: str) -> bool:
    try:
        config = get_config_store().load()
    except (OSError, ValueError):
        return False

    return document_id in config.allowed_source_ids


class AuthorizedRetriever:

    def __init__(self, retriever):
        self.retriever = retriever
        self.name = retriever.name

    def search(
        self,
        query,
        establishment_code=None,
        formation_id=None,
        top_k=5,
    ):
        result = self.retriever.search(
            query,
            establishment_code=establishment_code,
            formation_id=formation_id,
            top_k=top_k,
        )

        try:
            allowed = set(
                get_config_store().load().allowed_source_ids
            )
        except (OSError, ValueError):
            allowed = set()

        passages = [
            passage for passage in result.results
            if passage.document_id in allowed
        ]

        return result.model_copy(
            update={"results": passages}
        )


def build_authorized_rag(retriever, llm, respond):

    def rag(question, language):
        result = respond(
            question=question,
            language=language,
            retriever=AuthorizedRetriever(retriever),
            llm=llm,
        )

        return result.model_dump(mode="json")

    return rag
