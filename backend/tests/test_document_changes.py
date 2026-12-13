"""Tests d'intégration SA-48 : journal automatique des changements des documents.

    TEST_DATABASE_URL=... pytest tests/test_document_changes.py
"""
import os
import uuid

import pytest

if not os.getenv("TEST_DATABASE_URL"):
    pytest.skip("TEST_DATABASE_URL non défini", allow_module_level=True)
pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.core.database import engine  # noqa: E402
from app.main import app  # noqa: E402

client = TestClient(app)
ADMIN = {"X-Admin-Token": os.environ["ADMIN_API_TOKEN"]}
API = "/api/v1/documents"


def historique(did):
    r = client.get(f"{API}/{did}/historique", headers=ADMIN)
    assert r.status_code == 200, r.text
    return list(reversed(r.json()))  # du plus ancien au plus récent


def test_chaque_operation_est_journalisee():
    code = f"TEST-CHG-{uuid.uuid4().hex[:6].upper()}"
    r = client.post(API, data={"code": code, "titre": "Doc", "etablissement_code": "IIT"},
                    files={"fichier": ("a.txt", b"Version 1", "text/plain")}, headers=ADMIN)
    did = r.json()["id"]

    client.patch(f"{API}/{did}", json={"titre": "Doc renommé"}, headers=ADMIN)
    client.patch(f"{API}/{did}", json={"titre": "Doc renommé"}, headers=ADMIN)  # aucun changement réel
    client.post(f"{API}/{did}/publier", headers=ADMIN)
    client.post(f"{API}/{did}/versions", files={"fichier": ("b.txt", b"Version 2", "text/plain")}, headers=ADMIN)
    client.patch(f"{API}/{did}", json={"description": "Sans impact sur la recherche"}, headers=ADMIN)
    client.patch(f"{API}/{did}", json={"visibilite": "interne"}, headers=ADMIN)
    client.patch(f"{API}/{did}", json={"visibilite": "public"}, headers=ADMIN)
    client.post(f"{API}/{did}/retirer", headers=ADMIN)
    assert client.delete(f"{API}/{did}", headers=ADMIN).status_code == 204

    h = historique(did)  # toujours consultable après la suppression
    resume = [(c["type_changement"], c["indexation_requise"]) for c in h]
    assert resume == [
        ("ajout", False),             # brouillon : rien à indexer
        ("modification", False),      # titre : lu à la recherche, pas de réindexation
        ("publication", True),
        ("nouvelle_version", True),
        ("modification", False),      # description
        ("modification", True),       # devient interne -> à retirer de l'index
        ("modification", True),       # redevient public -> à réindexer
        ("retrait", True),
        ("suppression", True),
    ]
    assert h[1]["champs_modifies"] == ["titre"]
    assert (h[3]["ancienne_version"], h[3]["nouvelle_version"]) == (1, 2)
    assert (h[7]["ancien_statut"], h[7]["nouveau_statut"]) == ("publie", "retire")
    assert h[8]["operation"] == "DELETE" and all(c["traite_le"] is None for c in h)
    assert all(c["document_code"] == code for c in h)


def test_changement_sql_manuel_aussi_journalise():
    code = f"TEST-SQL-{uuid.uuid4().hex[:6].upper()}"
    with engine.begin() as conn:
        did = conn.execute(
            text("INSERT INTO documents (code, titre, statut, visibilite) VALUES (:c, 'x', 'publie', 'public') RETURNING id"),
            {"c": code},
        ).scalar_one()
        conn.execute(text("UPDATE documents SET updated_at = now() WHERE id = :i"), {"i": did})  # ignoré
        conn.execute(text("DELETE FROM documents WHERE id = :i"), {"i": did})
    assert [(c["operation"], c["indexation_requise"]) for c in historique(did)] == [("INSERT", True), ("DELETE", True)]


def test_historique_protege_et_404():
    assert client.get(f"{API}/1/historique").status_code == 401
    assert client.get(f"{API}/999999/historique", headers=ADMIN).status_code == 404
