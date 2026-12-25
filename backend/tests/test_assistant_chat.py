"""Tests SA-37 : dialogue multi-tours avec historique (sans GPU).

LLM simulé + mémoire en RAM (SA-26) + sessions visiteur SA-25 sur SQLite en mémoire
(SA-84 : la route de chat exige une session existante et possédée par l'appelant).
    pytest tests/test_assistant_chat.py
"""
import uuid

import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from app.core.database import get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.models.visitor_session import VisitorSessionRow  # noqa: E402
from app.schemas.llm import LLMHealthOut, UnderstandOut  # noqa: E402
from app.services.llm import LLMClient, LLMUnavailableError, get_llm_client  # noqa: E402
from app.services.memory import InMemoryConversationMemory, MemoryLimits, get_memory  # noqa: E402

API = "/api/v1/assistant/chat"


class ScriptedLLM(LLMClient):
    """Renvoie les réponses prévues dans l'ordre et garde les historiques reçus."""

    def __init__(self, reponses):
        self.reponses = list(reponses)
        self.historiques = []
        self.erreur = None

    def understand(self, message, language, history=None):
        if self.erreur:
            raise self.erreur
        self.historiques.append(history or [])
        intent, budget, online = self.reponses.pop(0)
        return UnderstandOut(
            intent=intent, budget_dt=budget, online=online, normalized_message=message,
            language=language, pipeline_version="test", model_id="fake", mock=True,
        )

    def health(self):
        return LLMHealthOut(reachable=True)


@pytest.fixture
def env():
    memoire = InMemoryConversationMemory(MemoryLimits())
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    VisitorSessionRow.__table__.create(engine)
    fabrique = sessionmaker(bind=engine, expire_on_commit=False)

    def db():
        session = fabrique()
        try:
            yield session
        finally:
            session.close()

    def installer(llm):
        app.dependency_overrides[get_llm_client] = lambda: llm
        app.dependency_overrides[get_memory] = lambda: memoire
        app.dependency_overrides[get_db] = db
        return TestClient(app)

    yield installer, memoire
    app.dependency_overrides.clear()
    engine.dispose()


def session(client):
    """Session visiteur réelle (SA-25) : le cookie est gardé par le TestClient."""
    r = client.post("/api/v1/visitor-sessions")
    assert r.status_code == 201
    return r.json()["session_id"]


def test_premier_message_sans_historique(env):
    installer, _ = env
    llm = ScriptedLLM([("orientation", 4000, None)])
    client = installer(llm)
    sid = session(client)
    r = client.post(f"{API}/{sid}", json={"message": "Nheb orientation fi IA, budget 4000 dt", "language": "arabizi"})
    assert r.status_code == 200
    body = r.json()
    assert body["history_sent"] == 0
    assert body["understanding"]["intent"] == "orientation"
    assert body["profil"] == {"intent": "orientation", "budget_dt": 4000, "online": None}
    assert llm.historiques == [[]]


def test_deuxieme_message_recoit_historique_et_profil_cumule(env):
    installer, _ = env
    llm = ScriptedLLM([("orientation", 4000, None), ("information", None, True)])
    client = installer(llm)
    sid = session(client)
    client.post(f"{API}/{sid}", json={"message": "Nheb orientation fi IA, budget 4000 dt", "language": "arabizi"})
    r = client.post(f"{API}/{sid}", json={"message": "w online?", "language": "arabizi"})

    body = r.json()
    assert body["history_sent"] == 2
    # le LLM a reçu le message précédent de l'étudiant et sa propre réponse
    assert llm.historiques[1][0] == {"role": "user", "content": "Nheb orientation fi IA, budget 4000 dt"}
    assert llm.historiques[1][1]["role"] == "assistant"
    assert '"budget_dt": 4000' in llm.historiques[1][1]["content"]
    # le budget du 1er message n'est pas oublié, la préférence en ligne s'ajoute
    assert body["profil"] == {"intent": "information", "budget_dt": 4000, "online": True}


def test_sessions_separees(env):
    installer, _ = env
    llm = ScriptedLLM([("orientation", 4000, None), ("orientation", None, None)])
    client = installer(llm)
    client.post(f"{API}/{session(client)}", json={"message": "budget 4000", "language": "fr"})
    r = client.post(f"{API}/{session(client)}", json={"message": "bonjour", "language": "fr"})
    assert r.json()["history_sent"] == 0
    assert r.json()["profil"]["budget_dt"] is None


def test_erreur_llm_rien_enregistre(env):
    installer, memoire = env
    llm = ScriptedLLM([])
    llm.erreur = LLMUnavailableError("Le service LLM est injoignable.")
    client = installer(llm)
    sid = session(client)
    r = client.post(f"{API}/{sid}", json={"message": "Bonjour", "language": "fr"})
    assert r.status_code == 503
    assert memoire.history(str(sid)) == []


def test_session_id_invalide(env):
    installer, _ = env
    r = installer(ScriptedLLM([])).post(f"{API}/pas-un-uuid", json={"message": "Bonjour"})
    assert r.status_code == 422


def test_historique_visible_dans_la_memoire_sa26(env):
    installer, _ = env
    client = installer(ScriptedLLM([("confirm", None, None)]))
    sid = session(client)
    client.post(f"{API}/{sid}", json={"message": "Ey nconfirmi", "language": "arabizi"})
    r = client.get(f"/api/v1/conversations/{sid}/messages")
    assert r.status_code == 200
    assert [m["role"] for m in r.json()["messages"]] == ["user", "assistant"]


# ---------- SA-84 : la conversation appartient à son visiteur ----------
def test_chat_sans_session_refuse(env):
    installer, _ = env
    r = installer(ScriptedLLM([])).post(f"{API}/{uuid.uuid4()}", json={"message": "Bonjour"})
    assert r.status_code == 401  # pas de cookie visiteur


def test_chat_session_d_un_autre_visiteur_refuse(env):
    installer, _ = env
    client = installer(ScriptedLLM([]))
    sid = session(client)
    intrus = TestClient(app)
    intrus.post("/api/v1/visitor-sessions")  # l'intrus a SON cookie, pas celui de sid
    assert intrus.post(f"{API}/{sid}", json={"message": "Bonjour"}).status_code == 403
