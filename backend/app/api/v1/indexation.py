"""SA-49 : suivi de l'indexation des documents (réservé au responsable).

GET /indexation/etat                 vue d'ensemble (traitements par statut, vecteurs FAISS...)
GET /indexation/jobs                 liste des traitements (filtres statut, document)
GET /documents/{id}/indexation       état de l'indexation d'un document
"""
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import require_responsable
from app.models import Document, DocumentChunk, IndexationJob
from app.schemas.catalog import Page
from app.schemas.indexation import EtatDocument, EtatGlobal, JobOut
from app.services import indexing

router = APIRouter(tags=["Indexation des documents (SA-49 / SA-50)"], dependencies=[Depends(require_responsable)])

StatutJob = Literal["en_attente", "en_cours", "termine", "echoue"]


@router.get("/indexation/etat", response_model=EtatGlobal)
def etat_global(db: Session = Depends(get_db)):
    par_statut = dict(db.execute(select(IndexationJob.statut, func.count()).group_by(IndexationJob.statut)).all())
    changements = db.scalar(text("SELECT count(*) FROM document_changes WHERE traite_le IS NULL")) or 0
    passages = db.scalar(select(func.count()).select_from(DocumentChunk)) or 0
    vecteurs, modele, erreur = None, None, None
    try:
        from app.services.vector import get_vector_index

        index = get_vector_index()
        index.store.recharger_si_modifie()
        vecteurs, modele = index.store.taille, index.embedder.name
    except Exception as exc:  # noqa: BLE001 - l'état doit rester consultable
        erreur = f"{type(exc).__name__}: {exc}"
    return EtatGlobal(
        traitements={s: par_statut.get(s, 0) for s in ("en_attente", "en_cours", "termine", "echoue")},
        changements_non_traites=changements,
        passages=passages,
        vecteurs_faiss=vecteurs,
        modele_embedding=modele,
        erreur_index=erreur,
    )


@router.get("/indexation/jobs", response_model=Page[JobOut])
def list_jobs(
    statut: StatutJob | None = None,
    document_id: int | None = None,
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    stmt = select(IndexationJob)
    if statut:
        stmt = stmt.where(IndexationJob.statut == statut)
    if document_id is not None:
        stmt = stmt.where(IndexationJob.document_id == document_id)
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    items = db.scalars(stmt.order_by(IndexationJob.id.desc()).limit(limit).offset(offset)).all()
    return Page(total=total or 0, limit=limit, offset=offset, items=items)


@router.get("/documents/{document_id}/indexation", response_model=EtatDocument)
def etat_document(document_id: int, db: Session = Depends(get_db)):
    if db.get(Document, document_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Document {document_id} introuvable.")
    return indexing.etat_document(db, document_id)
