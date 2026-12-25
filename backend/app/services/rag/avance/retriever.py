"""Moteurs « avance » et « corpus » de RAG_RETRIEVER : le pipeline avancé derrière le contrat 6.4."""
import logging
from contextlib import contextmanager
from dataclasses import replace

from app.services.rag.avance.pipeline import (
    Candidat, Filtres, Strategie, detecter_etablissement, detecter_semestre, rechercher,
)
from app.services.rag.avance.reranker import Reranker
from app.services.rag.contract import Passage, SearchResult
from app.services.rag.retriever import Retriever
from app.services.rag.vector_retriever import TOP_K_MAX, RechercheIndisponible

logger = logging.getLogger("smartcampus.rag")


def _passage(c: Candidat) -> Passage:
    return Passage(
        chunk_id=c.cle, document_id=c.document_id, content=c.contenu, source_url=c.source_url, title=c.titre,
        page_start=c.page_start, page_end=c.page_end, establishment_code=c.etablissement, formation_id=c.formation,
        score=round(min(max(c.cosinus, 0.0), 1.0), 3),
        rerank_score=None if c.score_rerank is None else round(c.score_rerank, 4),
    )


class RetrieverAvance(Retriever):
    classement_final = True

    def __init__(self, name: str, ouvrir_source, strategie: Strategie, reranker: Reranker | None, filtre_auto: bool = True):
        """`ouvrir_source` : fabrique d'un gestionnaire de contexte qui donne une SourcePassages."""
        self.name = name
        self._ouvrir_source = ouvrir_source
        self.strategie = strategie
        self.reranker = reranker
        self.filtre_auto = filtre_auto

    def search(self, query, establishment_code=None, formation_id=None, top_k=None):
        """Sans top_k (cas de /rag/answer) : Top-3 de la stratégie. /rag/search peut en demander plus."""
        final = self.strategie.top_final if top_k is None else max(1, min(int(top_k), TOP_K_MAX))
        strategie = replace(self.strategie, top_final=final, top_candidats=max(self.strategie.top_candidats, final))
        filtres = Filtres(establishment_code, formation_id)
        auto = None
        if self.filtre_auto:
            filtres = replace(filtres, semestre=detecter_semestre(query))
        if self.filtre_auto and not establishment_code:
            auto = detecter_etablissement(query)
            filtres = replace(filtres, etablissement=auto)
        try:
            with self._ouvrir_source() as source:
                r = rechercher(query, source, strategie, self.reranker, filtres)
                if auto and not r.passages:  # le filtre déduit ne doit jamais vider la recherche
                    r = rechercher(query, source, strategie, self.reranker, replace(filtres, etablissement=None))
        except Exception as exc:  # noqa: BLE001 - embedding injoignable, index absent, base...
            raise RechercheIndisponible(f"{type(exc).__name__}: {exc}") from exc
        logger.info("%s %s : %s passages, %s", self.name, strategie.nom, len(r.passages),
                    ", ".join(f"{k} {v:.0f} ms" for k, v in r.latences_ms.items()))
        return SearchResult(query=query, results=[_passage(c) for c in r.passages])


def creer_retriever_avance(choix: str, s) -> RetrieverAvance:
    from app.services.rag.avance.reranker import CrossEncoderReranker

    strategie = Strategie(mode=s.rag_mode.strip().lower(), top_candidats=s.rag_top_candidats, top_final=s.rag_top_final,
                          rerank=s.rag_rerank)
    reranker = CrossEncoderReranker(s.rag_rerank_model) if s.rag_rerank else None
    if choix == "corpus":
        from app.services.rag.avance.corpus_hybride import MODELE_CORPUS, SourceCorpus
        from app.services.vector.embeddings import SentenceTransformerEmbedder

        source = SourceCorpus(s.rag_corpus_index_dir, SentenceTransformerEmbedder(MODELE_CORPUS))

        @contextmanager
        def ouvrir():
            yield source
    else:
        from app.core.database import SessionLocal
        from app.services.rag.avance.sources import CacheBM25, SourceDocuments
        from app.services.rag.vector_retriever import vers_passage
        from app.services.vector.index import get_vector_index

        cache = CacheBM25()

        @contextmanager
        def ouvrir():
            with SessionLocal() as db:
                yield SourceDocuments(db, get_vector_index(), cache,
                                      lambda r: vers_passage(r, s.public_api_url, s.api_prefix))
    return RetrieverAvance(choix, ouvrir, strategie, reranker, s.rag_filtre_auto)
