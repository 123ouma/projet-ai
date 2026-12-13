"""Configuration commune des tests.

Les tests d'intégration (test_api.py, test_documents_api.py, test_indexation.py) ont besoin
d'une base PostgreSQL de test (TEST_DATABASE_URL). La configuration est lue une seule fois
(get_settings est mis en cache) : on fixe donc les variables ICI, avant tout import de l'app,
pour que l'ordre d'exécution des fichiers de test n'ait pas d'effet.
"""
import os
import tempfile

if os.getenv("TEST_DATABASE_URL"):
    os.environ["DATABASE_URL"] = os.environ["TEST_DATABASE_URL"]
os.environ.setdefault("ADMIN_API_TOKEN", "jeton-de-test")
os.environ.setdefault("DOCUMENTS_DIR", tempfile.mkdtemp(prefix="sc-documents-"))
os.environ.setdefault("VECTOR_INDEX_DIR", tempfile.mkdtemp(prefix="sc-faiss-"))
os.environ.setdefault("EMBEDDING_PROVIDER", "hashing")
