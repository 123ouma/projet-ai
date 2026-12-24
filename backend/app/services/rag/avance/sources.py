"""Source « documents publiés » : document_chunks (PostgreSQL) + index FAISS du worker (SA-46)."""
import threading

from sqlalchemy import select

from app.models import Document, DocumentChunk
from app.services.rag.avance.hybride import BM25
from app.services.rag.avance.pipeline import Candidat, SourcePassages
from app.services.vector.index import Resultat, VectorIndex


class CacheBM25:
    """Index BM25 des passages publiés, reconstruit seulement quand leur liste change. Un passage
    réindexé reçoit un nouvel id : comparer les id suffit donc à détecter une modification."""

    def __init__(self):
        self._ids: tuple[int, ...] | None = None
        self._bm25 = BM25({})
        self._verrou = threading.Lock()

    def obtenir(self, db, ids: list[int]) -> BM25:
        cle = tuple(sorted(ids))
        with self._verrou:
            if cle != self._ids:
                lignes = db.execute(select(DocumentChunk.id, DocumentChunk.contenu, Document.titre)
                                    .join(Document, Document.id == DocumentChunk.document_id)
                                    .where(DocumentChunk.id.in_(cle))).all()
                self._bm25 = BM25({str(i): f"{titre}\n{contenu}" for i, contenu, titre in lignes})
                self._ids = cle
            return self._bm25


class SourceDocuments(SourcePassages):
    """Une instance par requête : elle garde la session et le vecteur de la question."""

    def __init__(self, db, index: VectorIndex, cache: CacheBM25, vers_passage):
        self.db, self.index, self.cache, self._vers_passage = db, index, cache, vers_passage
        self._vecteur = None
        self.index.store.recharger_si_modifie()

    def _requete(self, question):
        if self._vecteur is None:
            self._vecteur = self.index.embedder.embed_query(question)
        return self._vecteur

    def _autorises(self, filtres):
        return self.index.ids_autorises(self.db, filtres.etablissement, filtres.formation)

    def dense(self, question, k, filtres):
        ids = self._autorises(filtres)
        return [str(i) for i, _ in self.index.store.rechercher(self._requete(question), k, ids)] if ids else []

    def lexical(self, question, k, filtres):
        ids = self._autorises(filtres)
        if not ids:
            return []
        # IDF calculé sur tous les passages publiés, pas sur le sous-ensemble filtré.
        bm25 = self.cache.obtenir(self.db, self.index.ids_autorises(self.db))
        return [c for c, _ in bm25.rechercher(question, k, {str(i) for i in ids})]

    def charger(self, question, cles):
        # Un passage écrit en base mais pas encore dans l'index FAISS chargé est ignoré.
        ids = [int(c) for c in cles if self.index.store.contient(int(c))]
        if not ids:
            return []
        lignes = {c.id: (c, d) for c, d in self.db.execute(
            select(DocumentChunk, Document).join(Document, Document.id == DocumentChunk.document_id)
            .where(DocumentChunk.id.in_(ids))).all()}
        ids = [i for i in ids if i in lignes]
        candidats = []
        for i, cos in zip(ids, self.index.store.cosinus(self._requete(question), ids), strict=True):
            chunk, document = lignes[i]
            p = self._vers_passage(Resultat(chunk, document, cos))
            candidats.append(Candidat(
                cle=p.chunk_id, texte=f"{document.titre}\n{chunk.contenu}", contenu=chunk.contenu, document_id=p.document_id,
                empreinte=chunk.content_hash, titre=p.title, etablissement=p.establishment_code, formation=p.formation_id,
                source_url=p.source_url, page_start=p.page_start, page_end=p.page_end, cosinus=cos,
            ))
        return candidats
