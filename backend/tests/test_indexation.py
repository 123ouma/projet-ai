"""Tests d'intégration SA-49 (et SA-50) : worker d'indexation, statuts, synchronisation FAISS.

    TEST_DATABASE_URL=... pytest tests/test_indexation.py
"""
import os
import uuid

import pytest

if not os.getenv("TEST_DATABASE_URL"):
    pytest.skip("TEST_DATABASE_URL non défini", allow_module_level=True)
pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import select  # noqa: E402

from app.core.database import SessionLocal  # noqa: E402
from app.main import app  # noqa: E402
from app.models import DocumentChunk, IndexationJob  # noqa: E402
from app.services import indexing  # noqa: E402
from app.services.vector import get_vector_index  # noqa: E402
from app.workers import indexer  # noqa: E402

client = TestClient(app)
ADMIN = {"X-Admin-Token": os.environ["ADMIN_API_TOKEN"]}
API = "/api/v1"


def creer(contenu: bytes, nom="doc.txt", publier=True, **champs):
    code = f"TEST-IDX-{uuid.uuid4().hex[:6].upper()}"
    data = {"code": code, "titre": f"Doc {code}", "etablissement_code": "IIT", "publier": str(publier).lower(), **champs}
    r = client.post(f"{API}/documents", data=data, files={"fichier": (nom, contenu, "text/plain")}, headers=ADMIN)
    assert r.status_code == 201, r.text
    return r.json()["id"], code


def traiter():
    with SessionLocal() as db:
        return indexing.traiter(db, get_vector_index(), max_jobs=200)


def etat(did):
    r = client.get(f"{API}/documents/{did}/indexation", headers=ADMIN)
    assert r.status_code == 200, r.text
    return r.json()


def chunks(did):
    with SessionLocal() as db:
        return db.scalars(select(DocumentChunk).where(DocumentChunk.document_id == did)).all()


def trouve(question, code, **filtres):
    with SessionLocal() as db:
        return code in {r.document.code for r in get_vector_index().rechercher(db, question, k=20, **filtres)}


def test_publication_indexee_automatiquement():
    did, code = creer("Les frais du cycle zorglub sont de 4321 DT par an.".encode())
    assert etat(did)["etat"] == "en_attente"
    bilan = traiter()
    assert bilan.changements >= 1
    e = etat(did)
    assert e["etat"] == "indexe" and e["passages"] == 1 and e["version_indexee"] == 1
    assert e["dernier_traitement"]["statut"] == "termine" and e["dernier_traitement"]["action"] == "indexer"
    assert trouve("frais cycle zorglub", code)


def test_brouillon_pas_indexe_puis_publication():
    did, code = creer(b"Brouillon du cycle quuxion.", publier=False)
    traiter()
    assert etat(did)["etat"] == "non_indexe" and not chunks(did)
    client.post(f"{API}/documents/{did}/publier", headers=ADMIN)
    traiter()
    assert etat(did)["etat"] == "indexe" and trouve("cycle quuxion", code)


def test_changements_rapproches_regroupes_en_un_traitement():
    did, _ = creer(b"Texte A du cycle blorp.")
    client.post(f"{API}/documents/{did}/versions", files={"fichier": ("b.txt", b"Texte B du cycle blorp.")}, headers=ADMIN)
    client.post(f"{API}/documents/{did}/versions", files={"fichier": ("c.txt", b"Texte C du cycle blorp.")}, headers=ADMIN)
    traiter()
    jobs = client.get(f"{API}/indexation/jobs", params={"document_id": did}, headers=ADMIN).json()
    assert jobs["total"] == 1 and jobs["items"][0]["version"] == 3
    assert [c.version for c in chunks(did)] == [3] and "Texte C" in chunks(did)[0].contenu


def test_document_illisible_echoue_avec_message():
    did, _ = creer(b"%PDF-1.4\nce n'est pas un vrai PDF", nom="casse.pdf")
    bilan = traiter()
    assert bilan.echoues >= 1
    e = etat(did)
    assert e["etat"] == "echoue" and "ExtractionError" in e["dernier_traitement"]["erreur"]
    echecs = client.get(f"{API}/indexation/jobs", params={"statut": "echoue"}, headers=ADMIN).json()
    assert did in {j["document_id"] for j in echecs["items"]}


def test_etat_global_et_protection():
    r = client.get(f"{API}/indexation/etat", headers=ADMIN)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["vecteurs_faiss"] is not None and body["modele_embedding"].startswith("hashing")
    assert set(body["traitements"]) == {"en_attente", "en_cours", "termine", "echoue"}
    assert client.get(f"{API}/indexation/etat").status_code == 401
    assert client.get(f"{API}/indexation/jobs").status_code == 401
    assert client.get(f"{API}/documents/999999/indexation", headers=ADMIN).status_code == 404


def test_worker_en_ligne_de_commande():
    creer(b"Document pour le worker CLI.")
    assert indexer.main(["--once"]) in (0, 1)
    with SessionLocal() as db:
        assert db.scalar(select(IndexationJob).where(IndexationJob.statut == "en_attente").limit(1)) is None


# ---------- SA-50 : modifications, suppressions, erreurs ----------
def test_retrait_visibilite_et_suppression_retirent_les_passages():
    did, code = creer(b"Reglement du cycle fnordique.")
    traiter()
    assert chunks(did) and trouve("cycle fnordique", code)

    client.patch(f"{API}/documents/{did}", json={"visibilite": "interne"}, headers=ADMIN)
    traiter()
    assert not chunks(did) and not trouve("cycle fnordique", code)
    client.patch(f"{API}/documents/{did}", json={"visibilite": "public"}, headers=ADMIN)
    traiter()
    assert chunks(did) and trouve("cycle fnordique", code)

    client.post(f"{API}/documents/{did}/retirer", headers=ADMIN)
    traiter()
    assert not chunks(did) and etat(did)["etat"] == "non_indexe"
    assert etat(did)["dernier_traitement"]["action"] == "retirer"

    client.post(f"{API}/documents/{did}/publier", headers=ADMIN)
    traiter()
    ids = [c.id for c in chunks(did)]
    assert ids and all(get_vector_index().store.contient(i) for i in ids)
    client.post(f"{API}/documents/{did}/retirer", headers=ADMIN)
    assert client.delete(f"{API}/documents/{did}", headers=ADMIN).status_code == 204
    traiter()
    assert not chunks(did) and not any(get_vector_index().store.contient(i) for i in ids)


def test_nouvelle_version_remplace_les_anciens_passages():
    did, code = creer(b"Ancien tarif du cycle plonk : 1000 DT.")
    traiter()
    anciens = [c.id for c in chunks(did)]
    client.post(f"{API}/documents/{did}/versions", files={"fichier": ("v2.txt", b"Nouveau tarif du cycle plonk : 2000 DT.")}, headers=ADMIN)
    traiter()
    nouveaux = chunks(did)
    assert [c.version for c in nouveaux] == [2] and "2000 DT" in nouveaux[0].contenu
    assert not any(get_vector_index().store.contient(i) for i in anciens)


def test_relance_sans_doublon():
    did, _ = creer(("Paragraphe du cycle wibble. " * 80).encode())
    traiter()
    avant = sorted((c.chunk_index, c.content_hash) for c in chunks(did))
    taille = get_vector_index().store.taille
    for _ in range(2):
        r = client.post(f"{API}/documents/{did}/reindexer", headers=ADMIN)
        assert r.status_code == 202 and r.json()["force"] is True
        traiter()
    apres = chunks(did)
    assert sorted((c.chunk_index, c.content_hash) for c in apres) == avant and len(avant) > 1
    assert get_vector_index().store.taille == taille
    # Sans « force », un document déjà à jour n'est pas retraité (mêmes id de passages)
    ids = sorted(c.id for c in apres)
    with SessionLocal() as db:
        indexing.mettre_en_file(db, did, "X", force=False)
        db.commit()
    traiter()
    assert sorted(c.id for c in chunks(did)) == ids


def test_relance_manuelle_d_un_echec():
    did, _ = creer(b"%PDF-1.4\ncasse", nom="casse.pdf")
    traiter()
    job = etat(did)["dernier_traitement"]
    assert job["statut"] == "echoue"
    assert client.post(f"{API}/indexation/jobs/{job['id']}/relancer").status_code == 401
    r = client.post(f"{API}/indexation/jobs/{job['id']}/relancer", headers=ADMIN)
    assert r.status_code == 200 and r.json()["statut"] == "en_attente" and r.json()["id"] == job["id"]
    assert client.post(f"{API}/indexation/jobs/{job['id']}/relancer", headers=ADMIN).status_code == 409  # pas échoué
    traiter()
    assert etat(did)["dernier_traitement"]["statut"] == "echoue"  # fichier toujours illisible
    # Correction : nouvelle version lisible -> nouveau traitement réussi
    client.post(f"{API}/documents/{did}/versions", files={"fichier": ("ok.txt", b"Version lisible.")}, headers=ADMIN)
    traiter()
    assert etat(did)["etat"] == "indexe"
    r = client.post(f"{API}/indexation/jobs/{job['id']}/relancer", headers=ADMIN)
    assert r.status_code == 409 and "plus récent" in r.json()["detail"]
    assert client.post(f"{API}/indexation/jobs/999999/relancer", headers=ADMIN).status_code == 404
    assert isinstance(client.post(f"{API}/indexation/relancer-echecs", headers=ADMIN).json(), list)


def test_erreur_passagere_nouvel_essai_automatique(monkeypatch):
    from app.services.vector.embeddings import EmbeddingError, HashingEmbedder
    from app.services.vector.index import VectorIndex

    class EnPanne(HashingEmbedder):
        def _embed(self, textes):
            raise EmbeddingError("Ollama injoignable (test)")

    normal = get_vector_index()
    panne = VectorIndex(normal.store, EnPanne(normal.store.dim), normal.stockage)
    panne.embedder.name = normal.embedder.name
    did, code = creer(b"Document du cycle zap pendant une panne.")
    with SessionLocal() as db:
        indexing.traiter(db, panne, max_jobs=200)
        job = db.scalar(select(IndexationJob).where(IndexationJob.document_id == did))
        assert job.statut == "en_attente" and job.tentatives == 1 and "Ollama injoignable" in job.erreur
        assert job.prochain_essai_le > job.updated_at.replace(microsecond=0)  # essai reporté
        for _ in range(3):  # on force les essais suivants tout de suite
            db.execute(IndexationJob.__table__.update().where(IndexationJob.id == job.id).values(prochain_essai_le=job.created_at))
            db.commit()
            indexing.traiter(db, panne, max_jobs=200)
        db.refresh(job)
        assert job.statut == "echoue" and job.tentatives == 3
    # Le service revient : relance manuelle -> succès
    client.post(f"{API}/indexation/jobs/{job.id}/relancer", headers=ADMIN)
    traiter()
    assert etat(did)["etat"] == "indexe" and trouve("cycle zap panne", code)


def test_traitement_interrompu_repris_et_coherence():
    did, _ = creer(b"Document du cycle crash.")
    with SessionLocal() as db:
        indexing.planifier_changements(db)
        job = indexing.prendre_job(db)  # le worker « meurt » pendant le traitement
        db.execute(IndexationJob.__table__.update().where(IndexationJob.id == job.id)
                   .values(demarre_le=job.created_at.replace(year=2000)))
        db.commit()
        assert indexing.recuperer_bloques(db, minutes=30) >= 1
        db.refresh(job)
        assert job.statut == "en_attente" and "Interrompu" in job.erreur
    traiter()
    assert etat(did)["etat"] == "indexe"
    with SessionLocal() as db:
        get_vector_index().reconstruire(db)
        rapport = indexing.verifier_coherence(db, get_vector_index())
    assert rapport["coherent"] and rapport["vecteurs_manquants"] == 0
    assert indexer.main(["--verifier"]) == 0
