"""SA-46 : alimentation et interrogation de la base vectorielle (FAISS + PostgreSQL).

    index = get_vector_index()
    index.indexer_document(db, document)   # extraction -> passages -> embeddings -> FAISS
    index.retirer_document(db, document_id)
    index.rechercher(db, "frais licence IIT", k=5)  # seulement documents publiés et publics

Règle de sécurité : la recherche ne voit QUE les passages de la version courante des
documents « publie » + « public ». Ce filtre est fait dans PostgreSQL (liste des id autorisés)
puis appliqué par FAISS pendant la recherche : un brouillon, un document interne, retiré
ou supprimé n'est jamais renvoyé, même si son vecteur est encore dans l'index.
"""
from dataclasses import dataclass
from functools import lru_cache

import numpy as np
from sqlalchemy import delete, func, select, text
from sqlalchemy.orm import Session

from app.models import Document, DocumentChunk, DocumentVersion, Etablissement
from app.services.documents import StockageDocuments
from app.services.vector.chunking import Morceau, decouper, empreinte, extraire_pages
from app.services.vector.embeddings import Embedder
from app.services.vector.faiss_store import FaissStore

# Verrou PostgreSQL : un seul écrivain à la fois sur l'index FAISS (plusieurs workers possibles).
VERROU_ECRITURE = 46_053


@dataclass(frozen=True)
class Preparation:
    """Résultat de l'extraction + découpage + embeddings, calculé hors transaction."""

    document_id: int
    code: str
    version: int
    morceaux: list[Morceau]
    vecteurs: np.ndarray


@dataclass(frozen=True)
class Resultat:
    chunk: DocumentChunk
    document: Document
    score: float


class VectorIndex:
    def __init__(self, store: FaissStore, embedder: Embedder, stockage: StockageDocuments,
                 taille: int = 800, chevauchement: int = 120):
        self.store = store
        self.embedder = embedder
        self.stockage = stockage
        self.taille = taille
        self.chevauchement = chevauchement

    # ---------- Écriture ----------
    def preparer(self, db: Session, document: Document, version: int | None = None) -> Preparation:
        version = version or document.version_courante
        fichier = db.scalar(
            select(DocumentVersion).where(DocumentVersion.document_id == document.id, DocumentVersion.version == version)
        )
        if fichier is None:
            raise FileNotFoundError(f"Version {version} du document {document.code} introuvable.")
        pages = extraire_pages(self.stockage.chemin_absolu(fichier.chemin), fichier.type_mime)
        morceaux = decouper(pages, self.taille, self.chevauchement)
        vecteurs = self.embedder.embed_passages([m.contenu for m in morceaux])
        return Preparation(document.id, document.code, version, morceaux, vecteurs)

    def _verrouiller(self, db: Session) -> None:
        db.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": VERROU_ECRITURE})
        self.store.recharger_si_modifie()  # un autre worker a pu écrire entre-temps

    def _ecrire(self, db: Session, modifier) -> int:
        """Exécute `modifier` sous verrou, sauvegarde FAISS puis valide PostgreSQL ;
        en cas d'erreur, annule les deux (l'index en mémoire est rechargé depuis le disque)."""
        try:
            self._verrouiller(db)
            resultat = modifier()
            self.store.sauvegarder()
            db.commit()
            return resultat
        except BaseException:
            db.rollback()
            self.store.charger()
            raise

    def remplacer(self, db: Session, prep: Preparation) -> int:
        """Remplace TOUS les passages du document par ceux de `prep` (aucun doublon possible)."""

        def modifier() -> int:
            anciens = list(db.scalars(select(DocumentChunk.id).where(DocumentChunk.document_id == prep.document_id)))
            db.execute(delete(DocumentChunk).where(DocumentChunk.document_id == prep.document_id))
            lignes = [
                DocumentChunk(
                    document_id=prep.document_id,
                    version=prep.version,
                    chunk_index=i,
                    chunk_code=f"{prep.code}-v{prep.version}-CH-{i:04d}",
                    contenu=m.contenu,
                    content_hash=empreinte(m.contenu),
                    page_start=m.page_start,
                    page_end=m.page_end,
                    embedding=prep.vecteurs[i - 1].astype("float32").tobytes(),
                    embedding_model=self.embedder.name,
                )
                for i, m in enumerate(prep.morceaux, start=1)
            ]
            db.add_all(lignes)
            db.flush()  # attribue les id = identifiants FAISS
            self.store.supprimer(anciens)
            self.store.ajouter([c.id for c in lignes], prep.vecteurs)
            return len(lignes)

        return self._ecrire(db, modifier)

    def indexer_document(self, db: Session, document: Document) -> int:
        return self.remplacer(db, self.preparer(db, document))

    def retirer_document(self, db: Session, document_id: int) -> int:
        """Supprime les passages et les vecteurs d'un document (retiré, supprimé, dépublié)."""

        def modifier() -> int:
            ids = list(db.scalars(select(DocumentChunk.id).where(DocumentChunk.document_id == document_id)))
            db.execute(delete(DocumentChunk).where(DocumentChunk.document_id == document_id))
            self.store.supprimer(ids)
            return len(ids)

        return self._ecrire(db, modifier)

    def reconstruire(self, db: Session) -> int:
        """Reconstruit tout l'index FAISS depuis document_chunks (recalcule les embeddings
        des passages créés avec un autre modèle)."""

        def modifier() -> int:
            chunks = list(db.scalars(select(DocumentChunk).order_by(DocumentChunk.id)))
            a_recalculer = [c for c in chunks if c.embedding_model != self.embedder.name]
            if a_recalculer:
                vecteurs = self.embedder.embed_passages([c.contenu for c in a_recalculer])
                for c, v in zip(a_recalculer, vecteurs):
                    c.embedding, c.embedding_model = v.astype("float32").tobytes(), self.embedder.name
                db.flush()
            matrice = np.vstack([c.vecteur for c in chunks]) if chunks else np.zeros((0, self.store.dim), "float32")
            self.store.reconstruire([c.id for c in chunks], matrice)
            return len(chunks)

        return self._ecrire(db, modifier)

    # ---------- Lecture ----------
    @staticmethod
    def ids_autorises(db: Session, etablissement: str | None = None, formation_id: str | int | None = None) -> list[int]:
        """Passages de la version courante des documents publiés et publics (+ filtres)."""
        stmt = (
            select(DocumentChunk.id)
            .join(Document, (Document.id == DocumentChunk.document_id) & (Document.version_courante == DocumentChunk.version))
            .where(Document.statut == "publie", Document.visibilite == "public")
        )
        if etablissement:
            stmt = stmt.join(Etablissement, Etablissement.id == Document.etablissement_id).where(
                func.lower(Etablissement.code) == etablissement.strip().lower()
            )
        if formation_id is not None and str(formation_id).strip():
            if not str(formation_id).strip().isdigit():
                return []
            stmt = stmt.where(Document.formation_id == int(formation_id))
        return list(db.scalars(stmt))

    def rechercher(self, db: Session, question: str, k: int = 5, etablissement: str | None = None,
                   formation_id: str | int | None = None) -> list[Resultat]:
        if not question.strip():
            return []
        self.store.recharger_si_modifie()
        autorises = self.ids_autorises(db, etablissement, formation_id)
        if not autorises:
            return []
        hits = self.store.rechercher(self.embedder.embed_query(question), k, autorises)
        if not hits:
            return []
        lignes = db.execute(
            select(DocumentChunk, Document)
            .join(Document, Document.id == DocumentChunk.document_id)
            .where(DocumentChunk.id.in_([i for i, _ in hits]))
        ).all()
        par_id = {c.id: (c, d) for c, d in lignes}
        return [Resultat(*par_id[i], score) for i, score in hits if i in par_id]


# ---------- Singletons (configuration .env) ----------
@lru_cache
def get_embedder() -> Embedder:
    from app.core.config import get_settings
    from app.services.vector.embeddings import creer_embedder

    s = get_settings()
    return creer_embedder(
        s.embedding_provider, s.embedding_model, s.embedding_dim, s.embedding_api_url,
        s.embedding_timeout_seconds, s.embedding_query_prefix, s.embedding_passage_prefix,
    )


def creer_store(charger: bool = True) -> FaissStore:
    from app.core.config import get_settings

    embedder = get_embedder()
    store = FaissStore(get_settings().vector_index_dir, embedder.dim, embedder.name)
    return store.charger() if charger else store


@lru_cache
def get_vector_index() -> VectorIndex:
    from app.core.config import get_settings
    from app.services.documents import get_stockage

    s = get_settings()
    return VectorIndex(creer_store(), get_embedder(), get_stockage(), s.chunk_size, s.chunk_overlap)
