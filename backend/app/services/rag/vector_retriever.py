"""SA-53 : recherche sémantique dans la base vectorielle FAISS (moteur réel du RAG).

Remplace SimulatedRetriever en respectant le même contrat 6.4 (SearchResult / Passage) :
la question du candidat est transformée en vecteur, FAISS renvoie les passages les plus
proches, PostgreSQL fournit le texte et les métadonnées.

Garanties :
- seuls les passages de la version courante de documents PUBLIÉS et PUBLICS sont cherchés
  (filtre appliqué pendant la recherche FAISS, voir services/vector/index.py) ;
- pas de doublon : un même texte présent dans plusieurs documents (ou deux passages
  identiques) n'est renvoyé qu'une fois, avec le meilleur score ;
- score = similarité cosinus ramenée dans [0, 1] (score technique, pas une probabilité).
"""
from app.services.rag.contract import Passage, SearchResult
from app.services.rag.retriever import Retriever
from app.services.vector.index import Resultat

SURECHANTILLONNAGE = 3  # on demande plus de passages à FAISS pour compenser le dédoublonnage
TOP_K_MAX = 20


class RechercheIndisponible(RuntimeError):
    """La base vectorielle ou le service d'embedding ne répond pas (-> HTTP 503)."""


def dedoublonner(resultats: list[Resultat], top_k: int) -> list[Resultat]:
    """Garde le meilleur passage pour chaque contenu (résultats déjà triés par score)."""
    vus: set[str] = set()
    uniques: list[Resultat] = []
    for r in sorted(resultats, key=lambda x: x.score, reverse=True):
        if r.chunk.content_hash in vus:
            continue
        vus.add(r.chunk.content_hash)
        uniques.append(r)
        if len(uniques) == top_k:
            break
    return uniques


def url_source(resultat: Resultat, base_publique: str, prefixe_api: str) -> str:
    """Lien affiché au candidat : l'URL officielle du document si elle est renseignée,
    sinon le téléchargement public de l'API (SA-41)."""
    if resultat.document.source_url:
        return resultat.document.source_url
    return f"{base_publique.rstrip('/')}{prefixe_api}/documents/{resultat.document.id}/fichier"


def vers_passage(r: Resultat, base_publique: str = "", prefixe_api: str = "/api/v1") -> Passage:
    return Passage(
        chunk_id=r.chunk.chunk_code,
        document_id=r.document.code,
        content=r.chunk.contenu,
        source_url=url_source(r, base_publique, prefixe_api),
        page_start=r.chunk.page_start,
        page_end=r.chunk.page_end,
        establishment_code=r.document.etablissement_code,
        formation_id=str(r.document.formation_id) if r.document.formation_id is not None else None,
        title=r.document.titre,
        score=round(min(max(r.score, 0.0), 1.0), 3),
    )


class FaissRetriever(Retriever):
    name = "faiss"

    def __init__(self, session_factory=None, index_factory=None, base_publique: str = "", prefixe_api: str = "/api/v1"):
        # Fabriques injectables (tests) ; par défaut : session SQLAlchemy et index partagé.
        if session_factory is None:
            from app.core.database import SessionLocal

            session_factory = SessionLocal
        if index_factory is None:
            from app.services.vector.index import get_vector_index

            index_factory = get_vector_index
        self._session_factory = session_factory
        self._index_factory = index_factory
        self.base_publique = base_publique
        self.prefixe_api = prefixe_api

    def search(self, query, establishment_code=None, formation_id=None, top_k=5):
        top_k = max(1, min(int(top_k), TOP_K_MAX))
        if not query or not query.strip():
            return SearchResult(query=query, results=[])
        try:
            index = self._index_factory()
            with self._session_factory() as db:
                resultats = index.rechercher(
                    db, query, k=top_k * SURECHANTILLONNAGE, etablissement=establishment_code, formation_id=formation_id
                )
                passages = [vers_passage(r, self.base_publique, self.prefixe_api) for r in dedoublonner(resultats, top_k)]
        except Exception as exc:  # noqa: BLE001 - embedding injoignable, index incompatible, base...
            raise RechercheIndisponible(f"{type(exc).__name__}: {exc}") from exc
        return SearchResult(query=query, results=passages)
