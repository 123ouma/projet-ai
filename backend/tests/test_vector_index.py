"""Tests d'intégration SA-46 : alimentation de la base vectorielle et filtre « publiés et autorisés ».

    TEST_DATABASE_URL=... pytest tests/test_vector_index.py
"""
import os

import pytest

if not os.getenv("TEST_DATABASE_URL"):
    pytest.skip("TEST_DATABASE_URL non défini", allow_module_level=True)

from sqlalchemy import select  # noqa: E402

from app.core.database import SessionLocal  # noqa: E402
from app.models import Document, DocumentChunk  # noqa: E402
from app.scripts import documents_test  # noqa: E402
from app.services.vector import get_vector_index  # noqa: E402


@pytest.fixture(scope="module")
def db():
    with SessionLocal() as session:
        documents_test.charger(session)
        yield session


def codes(resultats):
    return {r.document.code for r in resultats}


def test_documents_de_test_indexes(db):
    index = get_vector_index()
    ids = db.scalars(select(Document.id).where(Document.code.in_(documents_test.DOCUMENTS))).all()
    chunks = db.scalars(select(DocumentChunk).where(DocumentChunk.document_id.in_(ids))).all()
    assert len({c.document_id for c in chunks}) == len(documents_test.DOCUMENTS)
    assert all(index.store.contient(c.id) for c in chunks)
    assert all(c.embedding_model == index.embedder.name and c.vecteur.shape == (index.store.dim,) for c in chunks)


def test_recherche_uniquement_publies_et_publics(db):
    index = get_vector_index()
    for question in ["frais de scolarité licence informatique IIT", "remise note interne", "tarif 2024 périmé", "9999 DT brouillon"]:
        trouves = codes(index.rechercher(db, question, k=20))
        assert not trouves & documents_test.INTERDITS, question
    assert "TEST-IIT-TARIFS" in codes(index.rechercher(db, "frais de scolarité licence informatique", k=3))
    assert documents_test.verifier(db, "Quels sont les frais de la licence ?")


def test_filtres_etablissement_et_formation(db):
    index = get_vector_index()
    assert codes(index.rechercher(db, "frais total annuel", k=10, etablissement="isb")) == {"TEST-ISB-MASTER"}
    assert index.rechercher(db, "frais", k=10, etablissement="XYZ") == []
    assert index.rechercher(db, "frais", k=10, formation_id="pas-un-nombre") == []


def test_reindexation_sans_doublon(db):
    index = get_vector_index()
    doc = db.scalar(select(Document).where(Document.code == "TEST-IIT-TARIFS"))
    avant = index.store.taille
    n = index.indexer_document(db, doc)
    assert index.store.taille == avant
    assert db.scalar(select(DocumentChunk.id).where(DocumentChunk.document_id == doc.id).limit(1)) is not None
    assert len(db.scalars(select(DocumentChunk).where(DocumentChunk.document_id == doc.id)).all()) == n


def test_reconstruction_complete(db):
    index = get_vector_index()
    total = len(db.scalars(select(DocumentChunk.id)).all())
    assert index.reconstruire(db) == total and index.store.taille == total
