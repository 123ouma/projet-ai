from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel

from app.api.v1.agent_config import router
from app.core import security
from app.services.agent.agent_config import get_config_store
from app.services.agent.tool_policy import authorize_tool
from app.services.agent.tool_executor import execute_tools
from app.services.agent.source_policy import (
    authorize_source,
    AuthorizedRetriever,
)

URL = "/api/v1/agent/config"
HEADERS = {"X-Admin-Token": "test-token"}


@pytest.fixture(autouse=True)
def isolated_config(tmp_path, monkeypatch):
    monkeypatch.setenv(
        "SMARTCAMPUS_AGENT_CONFIG_PATH",
        str(tmp_path / "config.json"),
    )

    monkeypatch.setattr(
        security,
        "get_settings",
        lambda: SimpleNamespace(
            admin_api_token="test-token"
        ),
    )


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(router, prefix="/api/v1")
    return TestClient(app)


def test_default_config(client):
    response = client.get(URL, headers=HEADERS)

    assert response.status_code == 200
    assert len(response.json()["allowed_tools"]) == 8
    assert response.json()["allowed_source_ids"] == []


def test_unauthorized_get(client):
    assert client.get(URL).status_code == 401


def test_unauthorized_put(client):
    response = client.put(URL, json={
        "allowed_tools": [],
        "allowed_source_ids": [],
    })

    assert response.status_code == 401


def test_invalid_token(client):
    response = client.get(URL, headers={
        "X-Admin-Token": "wrong-token"
    })

    assert response.status_code == 401


def test_update_and_persistence(client):
    config = {
        "allowed_tools": ["search_formations"],
        "allowed_source_ids": ["doc-A"],
    }

    response = client.put(
        URL, json=config, headers=HEADERS
    )

    assert response.status_code == 200
    assert get_config_store().load().model_dump() == config
    assert client.get(URL, headers=HEADERS).json() == config


def test_unknown_tool_rejected(client):
    response = client.put(URL, headers=HEADERS, json={
        "allowed_tools": ["delete_user"],
        "allowed_source_ids": [],
    })

    assert response.status_code == 422


def test_duplicate_tools_rejected(client):
    response = client.put(URL, headers=HEADERS, json={
        "allowed_tools": [
            "search_formations",
            "search_formations",
        ],
        "allowed_source_ids": [],
    })

    assert response.status_code == 422


def test_invalid_source_rejected(client):
    response = client.put(URL, headers=HEADERS, json={
        "allowed_tools": [],
        "allowed_source_ids": [""],
    })

    assert response.status_code == 422


def test_tool_disabled_by_admin(client):
    response = client.put(URL, headers=HEADERS, json={
        "allowed_tools": ["search_formations"],
        "allowed_source_ids": [],
    })

    assert response.status_code == 200
    assert authorize_tool("search_formations").allowed
    assert not authorize_tool("search_tarifs").allowed


def test_disabled_tool_not_executed(client):
    response = client.put(URL, headers=HEADERS, json={
        "allowed_tools": [],
        "allowed_source_ids": [],
    })

    assert response.status_code == 200

    def forbidden_executor(call):
        pytest.fail("Disabled tool was executed")

    result = execute_tools(
        [{"tool": "search_formations", "arguments": {}}],
        forbidden_executor,
    )

    assert result[0]["status"] == "FORBIDDEN"


def test_source_authorization(client):
    response = client.put(URL, headers=HEADERS, json={
        "allowed_tools": [],
        "allowed_source_ids": ["doc-A", "doc-C"],
    })

    assert response.status_code == 200
    assert authorize_source("doc-A")
    assert not authorize_source("doc-B")
    assert authorize_source("doc-C")


class Passage(BaseModel):
    document_id: str
    content: str


class SearchResult(BaseModel):
    results: list[Passage]


class FakeRetriever:
    name = "faiss-test"

    def search(self, *args, **kwargs):
        return SearchResult(results=[
            Passage(document_id="doc-A", content="Allowed"),
            Passage(document_id="doc-B", content="Forbidden"),
        ])


def test_retriever_filters_sources(client):
    response = client.put(URL, headers=HEADERS, json={
        "allowed_tools": [],
        "allowed_source_ids": ["doc-A"],
    })

    assert response.status_code == 200

    retriever = AuthorizedRetriever(FakeRetriever())
    result = retriever.search("Test question")

    assert len(result.results) == 1
    assert result.results[0].document_id == "doc-A"


def test_empty_source_configuration():
    retriever = AuthorizedRetriever(FakeRetriever())
    result = retriever.search("Test question")

    assert result.results == []


def test_corrupted_config_blocks_access():
    get_config_store().path.write_text(
        "invalid json",
        encoding="utf-8",
    )

    assert not authorize_tool("search_formations").allowed
    assert not authorize_source("doc-A")

    retriever = AuthorizedRetriever(FakeRetriever())
    assert retriever.search("Test").results == []
