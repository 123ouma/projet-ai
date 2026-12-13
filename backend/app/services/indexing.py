"""SA-49 / SA-50 : traitement automatique et indexation des documents en arrière-plan.

Étapes (lancées en boucle par python -m app.workers.indexer) :

1. planifier_changements : lit les changements non traités (SA-48), les regroupe par
   document et crée UN traitement « en_attente » par document concerné.
2. prendre_job : réserve le prochain traitement (FOR UPDATE SKIP LOCKED : plusieurs workers
   peuvent tourner sans prendre le même traitement, jamais deux en même temps sur un document).
3. executer_job : décide de l'action d'après l'état ACTUEL du document (publié + public ?
   -> indexer la version courante ; sinon -> retirer ses passages), puis met à jour
   PostgreSQL et FAISS ensemble. Statut final : termine ou echoue (avec le message d'erreur).

Décider à l'exécution (et non à la planification) rend le traitement convergent : quelle que
soit la suite de changements, l'index finit par refléter l'état réel du document.

SA-50 (modifications, suppressions, erreurs) :
- nouvelle version / document modifié -> TOUS ses passages sont remplacés (jamais d'ajout à côté) ;
- document retiré, devenu interne ou supprimé -> passages et vecteurs supprimés ;
- erreur passagère -> nouvel essai automatique ; échec définitif -> relance manuelle (API) ;
- pas de doublon : un traitement en attente max par document, remplacement complet des passages,
  FAISS retire un id avant de le rajouter, et un document déjà à jour n'est pas retraité.
"""
import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.models import Document, DocumentChunk, IndexationJob
from app.services.vector.embeddings import EmbeddingError
from app.services.vector.index import VectorIndex

logger = logging.getLogger("smartcampus.indexation")


def _maintenant() -> datetime:
    return datetime.now(timezone.utc)


def action_pour(db: Session, document_id: int) -> tuple[str, int | None]:
    """(« indexer », version) si le document doit être cherchable, sinon (« retirer », None)."""
    doc = db.get(Document, document_id)
    if doc is not None and doc.statut == "publie" and doc.visibilite == "public":
        return "indexer", doc.version_courante
    return "retirer", None


def mettre_en_file(db: Session, document_id: int, code: str, force: bool = False) -> int:
    """Crée le traitement en attente du document, ou met à jour celui qui existe déjà
    (regroupement : dix changements rapprochés = un seul traitement). Ne valide pas."""
    action, version = action_pour(db, document_id)
    return db.execute(
        text(
            """
            INSERT INTO indexation_jobs (document_id, document_code, action, version, force)
            VALUES (:d, :c, :a, :v, :f)
            ON CONFLICT (document_id) WHERE statut = 'en_attente' DO UPDATE
               SET action = EXCLUDED.action, version = EXCLUDED.version,
                   document_code = EXCLUDED.document_code,
                   force = indexation_jobs.force OR EXCLUDED.force,
                   tentatives = 0, prochain_essai_le = now()
            RETURNING id
            """
        ),
        {"d": document_id, "c": code, "a": action, "v": version, "f": force},
    ).scalar_one()


def planifier_changements(db: Session, limite: int = 500) -> int:
    """Transforme les changements non traités en traitements. Renvoie le nombre de changements lus."""
    lignes = db.execute(
        text(
            """
            SELECT id, document_id, document_code, indexation_requise FROM document_changes
            WHERE traite_le IS NULL ORDER BY id LIMIT :l FOR UPDATE SKIP LOCKED
            """
        ),
        {"l": limite},
    ).all()
    if not lignes:
        db.rollback()
        return 0
    par_document: dict[int, list] = {}
    for ligne in lignes:
        par_document.setdefault(ligne.document_id, []).append(ligne)
    for document_id, changements in par_document.items():
        job_id = None
        if any(c.indexation_requise for c in changements):
            job_id = mettre_en_file(db, document_id, changements[-1].document_code)
        db.execute(
            text("UPDATE document_changes SET traite_le = clock_timestamp(), job_id = :j WHERE id = ANY(:ids)"),
            {"j": job_id, "ids": [c.id for c in changements]},
        )
    db.commit()
    return len(lignes)


def prendre_job(db: Session) -> IndexationJob | None:
    job_id = db.execute(
        text(
            """
            UPDATE indexation_jobs
               SET statut = 'en_cours', demarre_le = clock_timestamp(), termine_le = NULL,
                   tentatives = tentatives + 1
             WHERE id = (
                SELECT j.id FROM indexation_jobs j
                 WHERE j.statut = 'en_attente' AND j.prochain_essai_le <= now()
                   AND NOT EXISTS (SELECT 1 FROM indexation_jobs e
                                    WHERE e.document_id = j.document_id AND e.statut = 'en_cours')
                 ORDER BY j.prochain_essai_le, j.id
                 LIMIT 1 FOR UPDATE SKIP LOCKED)
            RETURNING id
            """
        )
    ).scalar()
    db.commit()
    return db.get(IndexationJob, job_id) if job_id else None


def passages_a_jour(db: Session, document: Document, index: VectorIndex) -> int | None:
    """Nombre de passages si le document est déjà indexé exactement dans sa version courante
    (même modèle d'embedding, vecteurs présents dans FAISS), sinon None."""
    chunks = db.execute(
        select(DocumentChunk.id, DocumentChunk.version, DocumentChunk.embedding_model, DocumentChunk.chunk_code)
        .where(DocumentChunk.document_id == document.id)
    ).all()
    prefixe = f"{document.code}-v{document.version_courante}-CH-"
    if not chunks or any(
        c.version != document.version_courante or c.embedding_model != index.embedder.name
        or not c.chunk_code.startswith(prefixe) or not index.store.contient(c.id)
        for c in chunks
    ):
        return None
    return len(chunks)


def executer_job(db: Session, index: VectorIndex, job: IndexationJob) -> IndexationJob:
    job_id = job.id
    try:
        action, version = action_pour(db, job.document_id)
        job.action, job.version = action, version
        if action == "retirer":
            passages = index.retirer_document(db, job.document_id)
        else:
            document = db.get(Document, job.document_id)
            passages = None if job.force else passages_a_jour(db, document, index)
            if passages is None:
                passages = index.remplacer(db, index.preparer(db, document))
        job = db.get(IndexationJob, job_id)
        job.statut, job.passages, job.erreur, job.termine_le = "termine", passages, None, _maintenant()
        db.commit()
        logger.info("Traitement %s : %s %s -> %s passage(s)", job_id, action, job.document_code, passages)
    except Exception as exc:  # noqa: BLE001 - toute erreur est enregistrée sur le traitement
        db.rollback()
        job = enregistrer_echec(db, job_id, exc)
    return job


def erreur_passagere(exc: BaseException) -> bool:
    """Erreur qui peut disparaître toute seule (service d'embedding ou base momentanément
    indisponible) -> relance automatique. Un fichier illisible ou absent ne se répare pas seul."""
    if isinstance(exc, FileNotFoundError):
        return False
    return isinstance(exc, (EmbeddingError, OperationalError, TimeoutError, ConnectionError, OSError))


def _limites():
    from app.core.config import get_settings

    s = get_settings()
    return s.indexer_max_tentatives, s.indexer_delai_relance_seconds


def _attente_existante(db: Session, document_id: int, sauf: int) -> int | None:
    return db.scalar(
        select(IndexationJob.id).where(
            IndexationJob.document_id == document_id, IndexationJob.statut == "en_attente", IndexationJob.id != sauf
        )
    )


def enregistrer_echec(db: Session, job_id: int, exc: Exception) -> IndexationJob:
    """SA-50 : erreur passagère -> nouvel essai automatique plus tard (délai doublé à chaque
    fois) tant que INDEXER_MAX_TENTATIVES n'est pas atteint ; sinon statut « echoue »."""
    job = db.get(IndexationJob, job_id)
    job.erreur = f"{type(exc).__name__}: {exc}"[:1000]
    max_tentatives, delai = _limites()
    autre = _attente_existante(db, job.document_id, job.id)
    if erreur_passagere(exc) and job.tentatives < max_tentatives and autre is None:
        job.statut = "en_attente"
        job.prochain_essai_le = _maintenant() + timedelta(seconds=delai * 2 ** (job.tentatives - 1))
        job.termine_le = None
        logger.warning("Traitement %s (%s) : %s -> nouvel essai à %s", job_id, job.document_code, job.erreur,
                       job.prochain_essai_le.isoformat(timespec="seconds"))
    else:
        job.statut, job.termine_le = "echoue", _maintenant()
        if autre is not None:
            job.erreur = f"{job.erreur} (un traitement plus récent, n° {autre}, est déjà prévu)"[:1000]
        logger.warning("Traitement %s échoué (%s) : %s", job_id, job.document_code, job.erreur)
    db.commit()
    return job


class RelanceImpossible(ValueError):
    pass


def relancer_job(db: Session, job_id: int) -> IndexationJob:
    """SA-50 : relance manuelle d'un traitement échoué. Le même traitement repart (pas de copie) ;
    s'il y a déjà un traitement en attente pour ce document, c'est lui qui est renvoyé."""
    job = db.scalar(select(IndexationJob).where(IndexationJob.id == job_id).with_for_update())
    if job is None:
        raise LookupError(f"Traitement {job_id} introuvable.")
    if job.statut != "echoue":
        raise RelanceImpossible(f"Seul un traitement échoué peut être relancé (statut actuel : {job.statut}).")
    plus_recent = db.scalar(
        select(IndexationJob.id).where(IndexationJob.document_id == job.document_id, IndexationJob.id > job.id).limit(1)
    )
    autre = _attente_existante(db, job.document_id, job.id)
    if autre is not None:
        db.commit()
        return db.get(IndexationJob, autre)
    if plus_recent is not None:
        raise RelanceImpossible(f"Un traitement plus récent (n° {plus_recent}) existe pour ce document.")
    job.statut, job.tentatives, job.force = "en_attente", 0, True
    job.prochain_essai_le, job.termine_le, job.demarre_le = _maintenant(), None, None
    db.commit()
    return job


def relancer_echecs(db: Session) -> list[int]:
    """Relance le dernier traitement de chaque document quand celui-ci a échoué."""
    derniers = db.execute(
        text(
            """
            SELECT DISTINCT ON (document_id) id, statut FROM indexation_jobs
            ORDER BY document_id, id DESC
            """
        )
    ).all()
    relances = []
    for ligne in derniers:
        if ligne.statut == "echoue":
            relances.append(relancer_job(db, ligne.id).id)
    return relances


def recuperer_bloques(db: Session, minutes: int) -> int:
    """Traitements restés « en_cours » trop longtemps (worker arrêté brutalement) : remis en attente."""
    limite = _maintenant() - timedelta(minutes=minutes)
    bloques = db.scalars(
        select(IndexationJob).where(IndexationJob.statut == "en_cours", IndexationJob.demarre_le < limite).with_for_update(skip_locked=True)
    ).all()
    for job in bloques:
        autre = _attente_existante(db, job.document_id, job.id)
        if autre is None:
            job.statut, job.prochain_essai_le = "en_attente", _maintenant()
            job.erreur = "Interrompu (worker arrêté ?) : remis en attente."
        else:
            job.statut, job.termine_le = "echoue", _maintenant()
            job.erreur = f"Interrompu ; remplacé par le traitement n° {autre}."
    db.commit()
    return len(bloques)


def verifier_coherence(db: Session, index: VectorIndex) -> dict:
    """Compare PostgreSQL et FAISS : vecteurs manquants, vecteurs en trop, passages orphelins."""
    index.store.recharger_si_modifie()
    ids_pg = set(db.scalars(select(DocumentChunk.id)))
    manquants = sorted(i for i in ids_pg if not index.store.contient(i))
    orphelins = db.scalar(
        text("SELECT count(*) FROM document_chunks c WHERE NOT EXISTS (SELECT 1 FROM documents d WHERE d.id = c.document_id)")
    )
    return {
        "passages_postgresql": len(ids_pg),
        "vecteurs_faiss": index.store.taille,
        "vecteurs_manquants": len(manquants),
        "vecteurs_en_trop": max(index.store.taille - (len(ids_pg) - len(manquants)), 0),
        "passages_orphelins": orphelins or 0,
        "coherent": not manquants and index.store.taille == len(ids_pg),
    }


@dataclass
class Bilan:
    changements: int = 0
    termines: int = 0
    echoues: int = 0
    reportes: int = 0  # erreur passagère : nouvel essai prévu (SA-50)
    traitements: list[int] = field(default_factory=list)


def traiter(db: Session, index: VectorIndex, max_jobs: int = 50) -> Bilan:
    """Un passage complet : reprise des traitements bloqués, planification, exécution."""
    from app.core.config import get_settings

    recuperer_bloques(db, get_settings().indexer_timeout_minutes)
    bilan = Bilan(changements=planifier_changements(db))
    for _ in range(max_jobs):
        job = prendre_job(db)
        if job is None:
            break
        job = executer_job(db, index, job)
        bilan.traitements.append(job.id)
        if job.statut == "termine":
            bilan.termines += 1
        elif job.statut == "echoue":
            bilan.echoues += 1
        else:
            bilan.reportes += 1
    return bilan


def reindexer_tout(db: Session) -> int:
    """Met en file une réindexation forcée de tous les documents (ex. après un changement de modèle)."""
    documents = db.execute(select(Document.id, Document.code)).all()
    for d in documents:
        mettre_en_file(db, d.id, d.code, force=True)
    db.commit()
    return len(documents)


def etat_document(db: Session, document_id: int) -> dict:
    """Résumé pour l'API : où en est l'indexation de ce document ?"""
    dernier = db.scalar(
        select(IndexationJob).where(IndexationJob.document_id == document_id).order_by(IndexationJob.id.desc()).limit(1)
    )
    passages = db.scalar(select(func.count()).where(DocumentChunk.document_id == document_id)) or 0
    version = db.scalar(select(func.max(DocumentChunk.version)).where(DocumentChunk.document_id == document_id))
    en_attente = db.scalar(
        select(func.count()).select_from(text("document_changes"))
        .where(text("document_id = :d AND traite_le IS NULL AND indexation_requise")).params(d=document_id)
    )
    if en_attente or (dernier is not None and dernier.statut == "en_attente"):
        etat = "en_attente"
    elif dernier is not None and dernier.statut in ("en_cours", "echoue"):
        etat = dernier.statut
    else:
        etat = "indexe" if passages else "non_indexe"
    return {"document_id": document_id, "etat": etat, "passages": passages, "version_indexee": version, "dernier_traitement": dernier}
