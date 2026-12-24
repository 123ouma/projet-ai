"""SA-41 : API de gestion des documents officiels.

Le responsable peut ajouter un document, consulter ses informations, les modifier,
publier une nouvelle version du fichier, publier ou retirer le document.
Toutes ces opérations sont réservées aux comptes autorisés (core/security.py).

Seul le téléchargement du fichier d'un document publié et public est ouvert à tous :
c'est le lien affiché comme source dans les réponses du chatbot (SA-55).
"""
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, Query, Response, UploadFile, status
from fastapi.responses import FileResponse
from pydantic import HttpUrl, TypeAdapter, ValidationError
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, noload, selectinload

from app.core.database import get_db
from app.core.security import est_responsable, require_responsable
from app.models import Document, DocumentChange, DocumentVersion, Etablissement, Formation
from app.schemas.catalog import Page
from app.schemas.document import (
    CODE_PATTERN,
    DocumentChangeOut,
    DocumentDetail,
    DocumentOut,
    DocumentUpdate,
    Langue,
    Statut,
    TypeDocument,
    Visibilite,
)
from app.services.documents import FichierInvalide, StockageDocuments, get_stockage

router = APIRouter(prefix="/documents", tags=["Documents officiels (SA-41)"])
_URL = TypeAdapter(HttpUrl)


def _maintenant() -> datetime:
    return datetime.now(timezone.utc)


def _document_or_404(db: Session, document_id: int) -> Document:
    document = db.scalar(
        select(Document).options(selectinload(Document.versions)).where(Document.id == document_id)
    )
    if document is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Document {document_id} introuvable.")
    return document


def _etablissement_id(db: Session, code: str | None) -> int | None:
    if not code:
        return None
    etab = db.scalar(select(Etablissement).where(func.lower(Etablissement.code) == code.strip().lower()))
    if etab is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"Établissement « {code} » inconnu.")
    return etab.id


def _verifier_formation(db: Session, formation_id: int | None, etablissement_id: int | None) -> None:
    if formation_id is None:
        return
    formation = db.get(Formation, formation_id)
    if formation is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"Formation {formation_id} inconnue.")
    if etablissement_id is not None and formation.etablissement_id != etablissement_id:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "La formation n'appartient pas à cet établissement.")


def _url_ou_none(valeur: str | None) -> str | None:
    if not valeur:
        return None
    try:
        return str(_URL.validate_python(valeur))
    except ValidationError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "source_url n'est pas une URL valide.") from exc


def _stocker(stockage: StockageDocuments, fichier: UploadFile, document_id: int, version: int):
    try:
        return stockage.enregistrer(fichier.file, fichier.filename or "", document_id, version)
    except FichierInvalide as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc


# ---------- Consultation (responsable) ----------
@router.get("", response_model=Page[DocumentOut], dependencies=[Depends(require_responsable)])
def list_documents(
    statut: Statut | None = None,
    etablissement: str | None = Query(None, description="Code établissement : IIT, ISB, ISA, 2i2s"),
    type_document: TypeDocument | None = None,
    q: str | None = Query(None, min_length=2, max_length=100, description="Recherche dans le code ou le titre"),
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    stmt = select(Document).outerjoin(Document.etablissement)
    if statut:
        stmt = stmt.where(Document.statut == statut)
    if etablissement:
        stmt = stmt.where(func.lower(Etablissement.code) == etablissement.lower())
    if type_document:
        stmt = stmt.where(Document.type_document == type_document)
    if q:
        motif = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        stmt = stmt.where(or_(Document.titre.ilike(motif, escape="\\"), Document.code.ilike(motif, escape="\\")))
    total = db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery()))
    items = db.scalars(stmt.order_by(Document.updated_at.desc(), Document.id.desc()).limit(limit).offset(offset)).unique().all()
    return Page(total=total or 0, limit=limit, offset=offset, items=items)


@router.get("/{document_id}", response_model=DocumentDetail, dependencies=[Depends(require_responsable)])
def get_document(document_id: int, db: Session = Depends(get_db)):
    return _document_or_404(db, document_id)


@router.get(
    "/{document_id}/historique",
    response_model=list[DocumentChangeOut],
    dependencies=[Depends(require_responsable)],
)
def get_history(document_id: int, db: Session = Depends(get_db)):
    """SA-48 : historique des changements (y compris d'un document supprimé), du plus récent au plus ancien."""
    changements = db.scalars(
        select(DocumentChange).where(DocumentChange.document_id == document_id).order_by(DocumentChange.id.desc())
    ).all()
    if not changements and db.get(Document, document_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Document {document_id} introuvable.")
    return changements


# ---------- Ajout ----------
@router.post(
    "",
    response_model=DocumentDetail,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_responsable)],
)
def create_document(
    fichier: UploadFile = File(..., description="PDF, DOCX, TXT ou MD"),
    code: str = Form(..., min_length=2, max_length=60, pattern=CODE_PATTERN, examples=["IIT-TARIFS-2026"]),
    titre: str = Form(..., min_length=1, max_length=300),
    type_document: TypeDocument = Form("autre"),
    etablissement_code: str | None = Form(None, max_length=10),
    formation_id: int | None = Form(None),
    langue: Langue = Form("fr"),
    visibilite: Visibilite = Form("public"),
    source_url: str | None = Form(None),
    description: str | None = Form(None, max_length=2000),
    note: str | None = Form(None, max_length=500),
    publier: bool = Form(False, description="Publier immédiatement (sinon : brouillon)"),
    db: Session = Depends(get_db),
    stockage: StockageDocuments = Depends(get_stockage),
):
    if not titre.strip():
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Le titre ne peut pas être vide.")
    etab_id = _etablissement_id(db, etablissement_code)
    _verifier_formation(db, formation_id, etab_id)
    if db.scalar(select(Document.id).where(Document.code == code)) is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Le code « {code} » est déjà utilisé.")

    document = Document(
        code=code,
        titre=titre.strip(),
        type_document=type_document,
        etablissement_id=etab_id,
        formation_id=formation_id,
        langue=langue,
        visibilite=visibilite,
        source_url=_url_ou_none(source_url),
        description=description,
        statut="publie" if publier else "brouillon",
        publie_le=_maintenant() if publier else None,
        version_courante=1,
    )
    db.add(document)
    db.flush()  # obtient l'id pour ranger le fichier
    stocke = _stocker(stockage, fichier, document.id, 1)
    try:
        db.add(DocumentVersion(document_id=document.id, version=1, note=note, **stocke.__dict__))
        db.commit()  # un code en doublon (course) lève IntegrityError -> 409 (main.py)
    except Exception:
        db.rollback()
        stockage.supprimer(stocke.chemin)
        raise
    return _document_or_404(db, document.id)


# ---------- Modification des informations ----------
@router.patch("/{document_id}", response_model=DocumentDetail, dependencies=[Depends(require_responsable)])
def update_document(document_id: int, payload: DocumentUpdate, db: Session = Depends(get_db)):
    document = _document_or_404(db, document_id)
    changes = payload.model_dump(exclude_unset=True)
    for champ in ("titre", "type_document", "langue", "visibilite"):
        if champ in changes and changes[champ] is None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"Le champ « {champ} » ne peut pas être vide.")
    if "etablissement_code" in changes:
        document.etablissement_id = _etablissement_id(db, changes.pop("etablissement_code"))
    if "source_url" in changes and changes["source_url"] is not None:
        changes["source_url"] = str(changes["source_url"])
    for champ, valeur in changes.items():
        setattr(document, champ, valeur)
    _verifier_formation(db, document.formation_id, document.etablissement_id)
    db.commit()
    return _document_or_404(db, document_id)


# ---------- Nouvelle version du fichier ----------
@router.post(
    "/{document_id}/versions",
    response_model=DocumentDetail,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_responsable)],
)
def add_version(
    document_id: int,
    fichier: UploadFile = File(..., description="PDF, DOCX, TXT ou MD"),
    note: str | None = Form(None, max_length=500),
    db: Session = Depends(get_db),
    stockage: StockageDocuments = Depends(get_stockage),
):
    """Dépose un nouveau fichier : il devient la version courante.

    Si le document est publié, la nouvelle version est publiée tout de suite (et réindexée).
    """
    document = db.scalar(
        select(Document).where(Document.id == document_id).with_for_update(of=Document).options(noload(Document.etablissement))
    )
    if document is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Document {document_id} introuvable.")
    courante = db.scalar(
        select(DocumentVersion).where(
            DocumentVersion.document_id == document_id, DocumentVersion.version == document.version_courante
        )
    )
    numero = document.version_courante + 1
    stocke = _stocker(stockage, fichier, document_id, numero)
    if courante is not None and courante.sha256 == stocke.sha256:
        stockage.supprimer(stocke.chemin)
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "Ce fichier est identique à la version courante.")
    try:
        db.add(DocumentVersion(document_id=document_id, version=numero, note=note, **stocke.__dict__))
        document.version_courante = numero
        db.commit()
    except Exception:
        db.rollback()
        stockage.supprimer(stocke.chemin)
        raise
    return _document_or_404(db, document_id)


# ---------- Publication / retrait ----------
@router.post("/{document_id}/publier", response_model=DocumentDetail, dependencies=[Depends(require_responsable)])
def publish_document(document_id: int, db: Session = Depends(get_db)):
    document = _document_or_404(db, document_id)
    if document.statut == "publie":
        raise HTTPException(status.HTTP_409_CONFLICT, "Le document est déjà publié.")
    document.statut = "publie"
    document.publie_le = _maintenant()
    document.retire_le = None
    db.commit()
    return _document_or_404(db, document_id)


@router.post("/{document_id}/retirer", response_model=DocumentDetail, dependencies=[Depends(require_responsable)])
def withdraw_document(document_id: int, db: Session = Depends(get_db)):
    """Retire le document : il n'est plus proposé aux candidats ni utilisé par le chatbot."""
    document = _document_or_404(db, document_id)
    if document.statut != "publie":
        raise HTTPException(status.HTTP_409_CONFLICT, "Seul un document publié peut être retiré.")
    document.statut = "retire"
    document.retire_le = _maintenant()
    db.commit()
    return _document_or_404(db, document_id)


@router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(require_responsable)])
def delete_document(
    document_id: int, db: Session = Depends(get_db), stockage: StockageDocuments = Depends(get_stockage)
):
    """Suppression définitive (brouillon ou document déjà retiré). Un document publié doit d'abord être retiré."""
    document = _document_or_404(db, document_id)
    if document.statut == "publie":
        raise HTTPException(status.HTTP_409_CONFLICT, "Retirer le document avant de le supprimer.")
    db.delete(document)
    db.commit()
    stockage.supprimer_dossier(document_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------- Fichier ----------
@router.get("/{document_id}/fichier", response_class=FileResponse)
def download_file(
    document_id: int,
    version: int | None = Query(None, ge=1, description="Par défaut : version courante"),
    x_admin_token: str | None = Header(default=None),
    db: Session = Depends(get_db),
    stockage: StockageDocuments = Depends(get_stockage),
):
    """Public pour la version courante d'un document publié et public ; sinon réservé au responsable."""
    document = db.scalar(select(Document).options(selectinload(Document.versions)).where(Document.id == document_id))
    public = (
        document is not None
        and document.statut == "publie"
        and document.visibilite == "public"
        and version in (None, document.version_courante)
    )
    if not public and not est_responsable(x_admin_token):
        # Même réponse qu'un document inexistant : on ne révèle pas les brouillons.
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Document {document_id} introuvable.")
    if document is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Document {document_id} introuvable.")
    fichier = document.version(version)
    if fichier is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Version {version} introuvable.")
    chemin = stockage.chemin_absolu(fichier.chemin)
    if not chemin.is_file():
        raise HTTPException(status.HTTP_410_GONE, "Le fichier n'est plus disponible sur le serveur.")
    return FileResponse(chemin, media_type=fichier.type_mime, filename=fichier.nom_fichier)
