"""Base de données vectorielle FAISS (SA-46) : embeddings, découpage, index et recherche.

PostgreSQL (document_chunks) = texte, métadonnées et embeddings des passages (référence).
FAISS (VECTOR_INDEX_DIR/index.faiss) = index de similarité, reconstructible à tout moment.
"""
from app.services.vector.chunking import ExtractionError, Morceau, decouper, empreinte, extraire_pages
from app.services.vector.embeddings import Embedder, EmbeddingError, HashingEmbedder, creer_embedder
from app.services.vector.faiss_store import FaissStore, IndexIncompatible
from app.services.vector.index import Resultat, VectorIndex, get_embedder, get_vector_index

__all__ = [
    "Embedder",
    "EmbeddingError",
    "ExtractionError",
    "FaissStore",
    "HashingEmbedder",
    "IndexIncompatible",
    "Morceau",
    "Resultat",
    "VectorIndex",
    "creer_embedder",
    "decouper",
    "empreinte",
    "extraire_pages",
    "get_embedder",
    "get_vector_index",
]
