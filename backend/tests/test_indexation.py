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
