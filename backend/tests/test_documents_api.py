"""Tests d'intégration SA-41 : API de gestion des documents officiels.

Nécessitent une base PostgreSQL de test migrée + seedée (voir test_api.py) :
    TEST_DATABASE_URL=... pytest tests/test_documents_api.py
"""
import os
import uuid

import pytest

if not os.getenv("TEST_DATABASE_URL"):
    pytest.skip("TEST_DATABASE_URL non défini", allow_module_level=True)
pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402

client = TestClient(app)
ADMIN = {"X-Admin-Token": os.environ["ADMIN_API_TOKEN"]}
API = "/api/v1/documents"
PDF = b"%PDF-1.4\n% test\n"


def nouveau_code() -> str:
    return f"TEST-{uuid.uuid4().hex[:8].upper()}"


def creer(code=None, contenu=b"DOCUMENT DE TEST. Frais 200 DT.", nom="fiche.txt", **champs):
    data = {"code": code or nouveau_code(), "titre": "Fiche de test", "etablissement_code": "IIT", **champs}
    return client.post(API, data=data, files={"fichier": (nom, contenu, "text/plain")}, headers=ADMIN)


def test_operations_reservees_au_responsable():
    assert client.get(API).status_code == 401
    r = client.post(API, data={"code": "X-1", "titre": "x"}, files={"fichier": ("a.txt", b"a")})
    assert r.status_code == 401
    assert client.post(f"{API}/1/publier").status_code == 401
    assert client.post(f"{API}/1/retirer").status_code == 401
    assert client.delete(f"{API}/1").status_code == 401


def test_cycle_de_vie_complet():
    r = creer(type_document="tarifs", description="Tarifs 2026-2027")
    assert r.status_code == 201, r.text
    doc = r.json()
    did = doc["id"]
    assert doc["statut"] == "brouillon" and doc["version_courante"] == 1
    assert doc["etablissement_code"] == "IIT" and len(doc["versions"]) == 1

    # Code déjà utilisé
    assert creer(code=doc["code"]).status_code == 409

    # Consultation et filtres
    assert client.get(f"{API}/{did}", headers=ADMIN).json()["code"] == doc["code"]
    liste = client.get(API, params={"q": doc["code"], "statut": "brouillon"}, headers=ADMIN).json()
    assert liste["total"] == 1 and liste["items"][0]["id"] == did

    # Brouillon : fichier invisible pour le public, visible pour le responsable
    assert client.get(f"{API}/{did}/fichier").status_code == 404
    assert client.get(f"{API}/{did}/fichier", headers=ADMIN).content.startswith(b"DOCUMENT DE TEST")

    # Modification des informations
    r = client.patch(f"{API}/{did}", json={"titre": "Fiche tarifs IIT", "source_url": "https://iit.tn/tarifs.pdf"}, headers=ADMIN)
    assert r.status_code == 200, r.text
    assert r.json()["titre"] == "Fiche tarifs IIT" and r.json()["source_url"] == "https://iit.tn/tarifs.pdf"
    assert client.patch(f"{API}/{did}", json={"titre": None}, headers=ADMIN).status_code == 422
    assert client.patch(f"{API}/{did}", json={"etablissement_code": "XXX"}, headers=ADMIN).status_code == 422
    assert client.patch(f"{API}/{did}", json={"statut": "publie"}, headers=ADMIN).status_code == 422  # champ interdit

    # Publication : le fichier devient public
    r = client.post(f"{API}/{did}/publier", headers=ADMIN)
    assert r.status_code == 200 and r.json()["statut"] == "publie" and r.json()["publie_le"]
    assert client.post(f"{API}/{did}/publier", headers=ADMIN).status_code == 409
    assert client.get(f"{API}/{did}/fichier").status_code == 200

    # Nouvelle version
    files = {"fichier": ("fiche-v2.txt", b"DOCUMENT DE TEST. Frais 250 DT.", "text/plain")}
    r = client.post(f"{API}/{did}/versions", files=files, data={"note": "Hausse des frais"}, headers=ADMIN)
    assert r.status_code == 201, r.text
    assert r.json()["version_courante"] == 2 and r.json()["statut"] == "publie"
    assert [v["version"] for v in r.json()["versions"]] == [1, 2]
    assert client.get(f"{API}/{did}/fichier").content.endswith(b"250 DT.")
    # L'ancienne version n'est pas publique, mais reste consultable par le responsable
    assert client.get(f"{API}/{did}/fichier", params={"version": 1}).status_code == 404
    assert client.get(f"{API}/{did}/fichier", params={"version": 1}, headers=ADMIN).content.endswith(b"200 DT.")
    # Même fichier que la version courante : refusé
    assert client.post(f"{API}/{did}/versions", files=files, headers=ADMIN).status_code == 409

    # Suppression interdite tant que le document est publié
    assert client.delete(f"{API}/{did}", headers=ADMIN).status_code == 409

    # Retrait : plus visible du public
    r = client.post(f"{API}/{did}/retirer", headers=ADMIN)
    assert r.status_code == 200 and r.json()["statut"] == "retire" and r.json()["retire_le"]
    assert client.post(f"{API}/{did}/retirer", headers=ADMIN).status_code == 409
    assert client.get(f"{API}/{did}/fichier").status_code == 404

    # Suppression définitive
    assert client.delete(f"{API}/{did}", headers=ADMIN).status_code == 204
    assert client.get(f"{API}/{did}", headers=ADMIN).status_code == 404


def test_document_interne_jamais_public():
    r = creer(visibilite="interne", publier="true")
    assert r.status_code == 201 and r.json()["statut"] == "publie"
    assert client.get(f"{API}/{r.json()['id']}/fichier").status_code == 404


def test_validations_a_la_creation():
    assert creer(code="minuscules").status_code == 422
    assert creer(nom="image.png").status_code == 422
    assert creer(nom="faux.pdf", contenu=b"pas un pdf").status_code == 422
    assert creer(etablissement_code="ZZZ").status_code == 422
    assert creer(source_url="pas une url").status_code == 422
    r = creer(nom="vrai.pdf", contenu=PDF)
    assert r.status_code == 201 and r.json()["versions"][0]["type_mime"] == "application/pdf"
