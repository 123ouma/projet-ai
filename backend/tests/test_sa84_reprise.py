"""Tests SA-84 : connexion progressive et reprise du dialogue.

Parcours : un visiteur discute sans compte → il se connecte au milieu de la conversation →
la session est liée à son compte (SA-29) → il retrouve et continue la même conversation,
même depuis un autre navigateur (sans cookie visiteur), grâce à GET /visitor-sessions/mine.
Base SQLite en mémoire + LLM simulé (fixtures de Fares, tests/test_visitor_linking.py).
    pytest tests/test_sa84_reprise.py
"""
from fastapi.testclient import TestClient

from app.main import app
from app.schemas.llm import LLMHealthOut, UnderstandOut
from app.services.llm import LLMClient, get_llm_client
from tests.test_visitor_linking import api, create_visitor_session, register  # noqa: F401

CHAT = "/api/v1/assistant/chat"


class LLMSimule(LLMClient):
    def __init__(self):
        self.historiques = []

    def understand(self, message, language, history=None):
        self.historiques.append(history or [])
        return UnderstandOut(intent="orientation", budget_dt=4000 if "4000" in message else None, online=None,
                             normalized_message=message, language=language, pipeline_version="t",
                             model_id="fake", mock=True)

    def health(self):
        return LLMHealthOut(reachable=True)


def test_parcours_visiteur_connexion_reprise(api):  # noqa: F811
    client, _, _ = api
    llm = LLMSimule()
    app.dependency_overrides[get_llm_client] = lambda: llm
    try:
        # 1) visiteur sans compte
        sid = create_visitor_session(client)
        assert client.post(f"{CHAT}/{sid}", json={"message": "budget 4000", "language": "fr"}).status_code == 200

        # 2) connexion progressive : il crée un compte au milieu du dialogue, la session est liée
        _, jeton = register(client)
        bearer = {"Authorization": f"Bearer {jeton}"}
        assert client.post(f"/api/v1/visitor-sessions/{sid}/claim", headers=bearer).status_code == 200

        # 3) autre navigateur : pas de cookie visiteur, seulement le compte
        autre = TestClient(app)
        mine = autre.get("/api/v1/visitor-sessions/mine", headers=bearer)
        assert mine.status_code == 200 and [s["session_id"] for s in mine.json()] == [str(sid)]
        historique = autre.get(f"/api/v1/conversations/{sid}/messages", headers=bearer).json()["messages"]
        assert [m["role"] for m in historique] == ["user", "assistant"]

        # 4) reprise : le message suivant reçoit l'historique et garde le budget
        r = autre.post(f"{CHAT}/{sid}", json={"message": "et en ligne ?", "language": "fr"}, headers=bearer)
        assert r.status_code == 200 and r.json()["history_sent"] == 2
        assert r.json()["profil"]["budget_dt"] == 4000

        # 5) une fois liée, le cookie visiteur seul ne suffit plus
        assert client.post(f"{CHAT}/{sid}", json={"message": "x", "language": "fr"}).status_code == 401
    finally:
        app.dependency_overrides.pop(get_llm_client, None)


def test_mine_exige_un_compte(api):  # noqa: F811
    client, _, _ = api
    assert client.get("/api/v1/visitor-sessions/mine").status_code == 401


def test_mine_ne_montre_que_mes_sessions(api):  # noqa: F811
    client, _, _ = api
    sid = create_visitor_session(client)
    _, jeton_a = register(client)
    client.post(f"/api/v1/visitor-sessions/{sid}/claim", headers={"Authorization": f"Bearer {jeton_a}"})
    _, jeton_b = register(TestClient(app))
    autre = TestClient(app).get("/api/v1/visitor-sessions/mine", headers={"Authorization": f"Bearer {jeton_b}"})
    assert autre.json() == []
    # et l'autre compte ne peut pas lire la conversation
    lecture = TestClient(app).get(f"/api/v1/conversations/{sid}/messages",
                                  headers={"Authorization": f"Bearer {jeton_b}"})
    assert lecture.status_code == 403


def test_mine_cache_les_sessions_terminees(api):  # noqa: F811
    client, _, _ = api
    sid = create_visitor_session(client)
    _, jeton = register(client)
    bearer = {"Authorization": f"Bearer {jeton}"}
    client.post(f"/api/v1/visitor-sessions/{sid}/claim", headers=bearer)
    assert client.delete(f"/api/v1/visitor-sessions/{sid}", headers=bearer).status_code in (200, 204)
    assert client.get("/api/v1/visitor-sessions/mine", headers=bearer).json() == []
