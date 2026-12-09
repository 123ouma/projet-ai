"""Tests SA-65 : outils de consultation de l'agent (sans base de données).

Les API de Marwen sont simulées avec httpx.MockTransport, avec le même format JSON
(montants en chaînes décimales, pages {total, limit, offset, items}).
    pytest tests/test_agent_tools.py
"""
import httpx
import pytest

from app.services.agent.tools import CatalogApi, ToolCall, ToolRegistry, ToolStatus

IIT = {"id": 1, "code": "IIT", "nom": "Institut International de Technologie", "ville": "Sfax", "site_web": "https://www.iit.tn"}
ISB = {"id": 2, "code": "ISB", "nom": "International School of Business", "ville": "Sfax", "site_web": None}


def formation(id_, etab, intitule="Licence en informatique", niveau="licence"):
    return {"id": id_, "code": f"F-{id_}", "intitule": intitule, "niveau": niveau, "domaine": "informatique",
            "duree_annees": 3, "langue_enseignement": "français", "actif": True, "etablissement": etab}


def tarif(id_, total="5200.000"):
    return {"formation_id": id_, "annee_universitaire": "2026-2027", "frais_inscription": "200.000",
            "frais_scolarite": "5000.000", "devise": "TND", "modalites_paiement": "3 tranches",
            "remarques": None, "total_annuel": total}


CONDITIONS = {"formation_id": 1, "diplome_requis": "Baccalauréat", "niveau_acces": "Bac", "moyenne_minimale": "10.00",
              "test_anglais_requis": False, "entretien_requis": True, "pieces_requises": ["CIN", "Relevé du bac"],
              "description": None}


def faux_catalogue(request: httpx.Request) -> httpx.Response:
    path, p = request.url.path, dict(request.url.params)
    if path == "/api/v1/etablissements":
        return httpx.Response(200, json=[IIT, ISB])
    if path == "/api/v1/formations":
        items = [formation(1, IIT), formation(2, ISB, "Licence en gestion")]
        if p.get("etablissement"):
            items = [f for f in items if f["etablissement"]["code"].lower() == p["etablissement"].lower()]
        return httpx.Response(200, json={"total": len(items), "limit": int(p.get("limit", 20)), "offset": 0, "items": items})
    if path == "/api/v1/formations/compare":
        return httpx.Response(200, json={"annee_universitaire": "2026-2027", "formations": [
            {"formation": formation(1, IIT), "tarif": tarif(1), "conditions": CONDITIONS},
            {"formation": formation(2, ISB), "tarif": None, "conditions": None}]})
    if path == "/api/v1/tarifs":
        assert p["budget_max"] == "5500.0"
        return httpx.Response(200, json={"total": 1, "limit": 10, "offset": 0,
                                         "items": [{**tarif(1), "formation": formation(1, IIT)}]})
    if path.startswith("/api/v1/formations/"):
        parts = path.split("/")
        fid = int(parts[4])
        if fid not in (1, 2):
            return httpx.Response(404, json={"detail": "Formation introuvable."})
        etab = IIT if fid == 1 else ISB
        if len(parts) == 5:
            return httpx.Response(200, json={**formation(fid, etab), "description": "Formation de 3 ans.", "modules": [{}] * 4})
        sous = parts[5]
        if sous == "programme":
            return httpx.Response(200, json={"formation_id": fid, "total_credits": "60.0", "modules": [
                {"id": 1, "annee": 1, "semestre": 1, "intitule": "Algorithmique", "credits": "6.0", "volume_horaire": 42, "ordre": 1}]})
        if sous == "tarifs":
            return httpx.Response(200, json=[tarif(fid)] if fid == 1 else [])
        if sous == "conditions":
            if fid == 2:
                return httpx.Response(404, json={"detail": "Conditions d'admission non renseignées pour cette formation."})
            return httpx.Response(200, json=CONDITIONS)
    return httpx.Response(500, json={"detail": "route non simulée"})


@pytest.fixture
def registry():
    return ToolRegistry(CatalogApi("http://catalogue.test/api/v1", transport=httpx.MockTransport(faux_catalogue)))


def appel(registry, tool, **arguments):
    return registry.execute(ToolCall(call_id="call-001", tool=tool, arguments=arguments))


# ---------- Descriptions ----------
def test_huit_outils_read_publies(registry):
    defs = {d.name: d for d in registry.definitions()}
    assert set(defs) == {"list_etablissements", "search_formations", "get_formation", "get_programme",
                         "get_tarifs", "get_conditions", "search_tarifs", "compare_formations"}
    assert all(d.kind == "READ" and not d.requires_auth and not d.requires_confirmation for d in defs.values())
    assert defs["get_tarifs"].input_schema["required"] == ["formation_id"]
    assert defs["search_formations"].input_schema["additionalProperties"] is False


# ---------- Chaque outil ----------
def test_list_etablissements(registry):
    r = appel(registry, "list_etablissements")
    assert r.status == ToolStatus.OK and r.call_id == "call-001"
    assert [e["code"] for e in r.data] == ["IIT", "ISB"]
    assert r.sources[1].source_url is None  # URL absente : null, jamais inventée


def test_search_formations_filtre(registry):
    r = appel(registry, "search_formations", etablissement="IIT", texte="info")
    assert r.status == ToolStatus.OK
    assert r.data["total"] == 1 and r.data["formations"][0]["etablissement"] == "IIT"
    assert r.sources[0].establishment_code == "IIT" and r.sources[0].source_url == "https://www.iit.tn"


def test_get_formation(registry):
    r = appel(registry, "get_formation", formation_id=1)
    assert r.data["intitule"] == "Licence en informatique" and r.data["nombre_modules"] == 4


def test_get_programme(registry):
    r = appel(registry, "get_programme", formation_id=1)
    assert r.data["total_credits"] == 60.0
    assert r.data["modules"][0] == {"annee": 1, "semestre": 1, "intitule": "Algorithmique", "credits": 6.0, "volume_horaire": 42}


def test_get_tarifs_montants_en_nombres(registry):
    r = appel(registry, "get_tarifs", formation_id=1, annee="2026-2027")
    t = r.data["tarifs"][0]
    assert (t["frais_inscription"], t["frais_scolarite"], t["total_annuel"]) == (200.0, 5000.0, 5200.0)


def test_get_tarifs_absents_jamais_inventes(registry):
    r = appel(registry, "get_tarifs", formation_id=2)
    assert r.status == ToolStatus.OK and r.data["tarifs"] == []
    assert "Aucun tarif officiel" in r.data["message"]


def test_get_conditions(registry):
    r = appel(registry, "get_conditions", formation_id=1)
    assert r.data["diplome_requis"] == "Baccalauréat" and r.data["moyenne_minimale"] == 10.0


def test_get_conditions_non_renseignees(registry):
    r = appel(registry, "get_conditions", formation_id=2)
    assert r.status == ToolStatus.NOT_FOUND and "non renseignées" in r.error


def test_search_tarifs_par_budget(registry):
    r = appel(registry, "search_tarifs", budget_max_dt=5500)
    assert r.data["total"] == 1 and r.data["resultats"][0]["tarif"]["total_annuel"] == 5200.0


def test_compare_formations(registry):
    r = appel(registry, "compare_formations", formation_ids=[1, 2])
    a, b = r.data["formations"]
    assert a["tarif"]["total_annuel"] == 5200.0 and b["tarif"] is None and b["conditions"] is None
    assert {s.establishment_code for s in r.sources} == {"IIT", "ISB"}


# ---------- Erreurs du contrat ----------
def test_formation_introuvable(registry):
    r = appel(registry, "get_formation", formation_id=99)
    assert r.status == ToolStatus.NOT_FOUND and r.data is None


@pytest.mark.parametrize(
    ("tool", "arguments"),
    [
        ("get_tarifs", {}),  # formation_id obligatoire
        ("get_tarifs", {"formation_id": 1, "annee": "2026"}),  # format d'année
        ("get_tarifs", {"formation_id": 1, "annee": "2026-2028"}),  # années non consécutives
        ("search_formations", {"etablissement": "ESPRIT"}),  # établissement hors NAU
        ("search_formations", {"pirate": True}),  # argument inconnu
        ("compare_formations", {"formation_ids": [1]}),  # une seule formation
        ("compare_formations", {"formation_ids": [1, 1]}),  # doublon
    ],
)
def test_arguments_invalides(registry, tool, arguments):
    r = appel(registry, tool, **arguments)
    assert r.status == ToolStatus.INVALID_ARGUMENTS and r.error.startswith("Arguments invalides")


def test_outil_inconnu(registry):
    r = appel(registry, "delete_formation", formation_id=1)
    assert r.status == ToolStatus.INVALID_ARGUMENTS and "Outil inconnu" in r.error


def test_catalogue_injoignable():
    def panne(request):
        raise httpx.ConnectError("refused", request=request)

    reg = ToolRegistry(CatalogApi("http://catalogue.test/api/v1", transport=httpx.MockTransport(panne)))
    r = appel(reg, "list_etablissements")
    assert r.status == ToolStatus.UNAVAILABLE and "injoignable" in r.error


def test_erreur_serveur_catalogue():
    reg = ToolRegistry(CatalogApi("http://catalogue.test/api/v1",
                                  transport=httpx.MockTransport(lambda r: httpx.Response(500, json={"detail": "boom"}))))
    assert appel(reg, "list_etablissements").status == ToolStatus.UNAVAILABLE


# ---------- Routes ----------
def test_routes_agent(registry):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from app.main import app
    from app.services.agent.tools import get_tool_registry

    app.dependency_overrides[get_tool_registry] = lambda: registry
    try:
        client = TestClient(app)
        assert len(client.get("/api/v1/agent/tools").json()) == 8
        r = client.post("/api/v1/agent/tools/call", json={"call_id": "c-1", "tool": "get_tarifs", "arguments": {"formation_id": 1}})
        assert r.status_code == 200 and r.json()["status"] == "OK"
        r = client.post("/api/v1/agent/tools/call", json={"call_id": "c-2", "tool": "get_tarifs", "arguments": {}})
        assert r.json()["status"] == "INVALID_ARGUMENTS"
    finally:
        app.dependency_overrides.clear()
