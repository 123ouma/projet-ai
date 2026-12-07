"""Tests SA-36 : connexion backend ↔ service LLM local RC3 (Ollama), sans modèle ni base de données.

Le service LLM est simulé avec httpx.MockTransport : on vérifie l'envoi de la clé,
le format de la requête, la lecture du JSON et la gestion des erreurs.
    pytest tests/test_llm.py
"""
import httpx
import pytest

from app.services.llm import HttpLLMClient, LLMBadResponseError, LLMUnavailableError

KEY = "cle-de-test"


def reponse_llm(intent="orientation", budget=None, online=None, language="fr", mock=False):
    return {
        "intent": intent,
        "budget_dt": budget,
        "online": online,
        "normalized_message": "message",
        "language": language,
        "pipeline_version": "qlora-v4-rc3",
        "model_id": "smartcampus-qlora-chat",
        "mock": mock,
    }


def client_avec(handler, api_key=KEY):
    return HttpLLMClient("http://llm.test", api_key, transport=httpx.MockTransport(handler))


@pytest.mark.parametrize(
    ("language", "message", "attendu"),
    [
        ("fr", "Je veux une formation en IA à distance, budget 5000 dinars", reponse_llm("orientation", 5000, True, "fr")),
        ("en", "I want to register in computer science", reponse_llm("registration", None, None, "en")),
        ("arabizi", "Faskhouli demande préinscription mte3i.", reponse_llm("cancel", None, None, "arabizi")),
    ],
)
def test_understand_trois_langues(language, message, attendu):
    recu = {}

    def handler(request: httpx.Request):
        recu["url"] = str(request.url)
        recu["cle"] = request.headers.get("X-API-Key")
        recu["json"] = httpx.Response(200, content=request.content).json()
        return httpx.Response(200, json=attendu)

    resultat = client_avec(handler).understand(message, language)

    assert recu["url"] == "http://llm.test/understand"
    assert recu["cle"] == KEY
    assert recu["json"] == {"message": message, "language": language}
    assert resultat.intent == attendu["intent"]
    assert resultat.budget_dt == attendu["budget_dt"]
    assert resultat.online == attendu["online"]
    assert resultat.mock is False


def test_mode_mock_signale():
    client = client_avec(lambda r: httpx.Response(200, json=reponse_llm("unclear", mock=True)))
    assert client.understand("Bonjour", "fr").mock is True


def test_sans_cle_pas_d_entete():
    """Le service RC3 local n'exige pas de clé : sans LLM_API_KEY, aucun en-tête n'est envoyé."""
    recu = {}

    def handler(request):
        recu["cle"] = request.headers.get("X-API-Key")
        return httpx.Response(200, json=reponse_llm())

    resultat = client_avec(handler, api_key=None).understand("Bonjour", "fr")
    assert recu["cle"] is None
    assert resultat.intent == "orientation"


def test_service_pas_pret_503():
    client = client_avec(lambda r: httpx.Response(503, json={"detail": "Ollama unavailable"}))
    with pytest.raises(LLMUnavailableError):
        client.understand("Bonjour", "fr")


def test_service_injoignable():
    def handler(request):
        raise httpx.ConnectError("refused", request=request)

    with pytest.raises(LLMUnavailableError):
        client_avec(handler).understand("Bonjour", "fr")


def test_delai_depasse():
    def handler(request):
        raise httpx.ReadTimeout("timeout", request=request)

    with pytest.raises(LLMUnavailableError):
        client_avec(handler).understand("Bonjour", "fr")


def test_cle_refusee():
    client = client_avec(lambda r: httpx.Response(401, json={"detail": "Invalid API key"}))
    with pytest.raises(LLMBadResponseError):
        client.understand("Bonjour", "fr")


def test_inference_echouee():
    client = client_avec(lambda r: httpx.Response(502, json={"detail": "LLM inference failed"}))
    with pytest.raises(LLMBadResponseError):
        client.understand("Bonjour", "fr")


@pytest.mark.parametrize(
    "contenu",
    [
        {"intent": "inconnue", "budget_dt": None, "online": None},  # intention hors liste + champs manquants
        {**reponse_llm(), "budget_dt": "beaucoup"},  # budget non entier
    ],
)
def test_reponse_invalide(contenu):
    client = client_avec(lambda r: httpx.Response(200, json=contenu))
    with pytest.raises(LLMBadResponseError):
        client.understand("Bonjour", "fr")


def test_reponse_non_json():
    client = client_avec(lambda r: httpx.Response(200, text="pas du json"))
    with pytest.raises(LLMBadResponseError):
        client.understand("Bonjour", "fr")


def test_health_rc3_running():
    def handler(request):
        assert request.url.path == "/health"
        return httpx.Response(200, json={"status": "running", "model": "smartcampus-qlora-chat",
                                         "model_available": True, "deployment": "local"})

    sante = client_avec(handler).health()
    assert sante.reachable is True and sante.mock is False and sante.model == "smartcampus-qlora-chat"


def test_health_modele_absent():
    client = client_avec(lambda r: httpx.Response(200, json={"status": "model_missing", "model": "x"}))
    sante = client.health()
    assert sante.reachable is False and sante.status == "model_missing"


def test_health_ollama_arrete():
    client = client_avec(lambda r: httpx.Response(503, json={"detail": "Ollama unavailable"}))
    assert client.health().reachable is False


def test_health_injoignable():
    def handler(request):
        raise httpx.ConnectError("refused", request=request)

    assert client_avec(handler).health().reachable is False


# ---------- SA-37 : champ history ----------
def test_history_envoye_si_present():
    recu = {}

    def handler(request):
        recu["json"] = httpx.Response(200, content=request.content).json()
        return httpx.Response(200, json=reponse_llm("confirm"))

    historique = [
        {"role": "user", "content": "Nheb préinscription fi licence info"},
        {"role": "assistant", "content": '{"intent": "registration", "budget_dt": null, "online": null}'},
    ]
    client_avec(handler).understand("Ey nconfirmi", "arabizi", history=historique)
    assert recu["json"] == {"message": "Ey nconfirmi", "language": "arabizi", "history": historique}


@pytest.mark.parametrize("historique", [None, []])
def test_history_absent_requete_identique_sa36(historique):
    recu = {}

    def handler(request):
        recu["json"] = httpx.Response(200, content=request.content).json()
        return httpx.Response(200, json=reponse_llm())

    client_avec(handler).understand("Bonjour", "fr", history=historique)
    assert recu["json"] == {"message": "Bonjour", "language": "fr"}  # pas de clé history


# ---------- /generate (préparation SA-54) ----------
def reponse_generate(language="fr", mode="llm_free_generation", status="success", texte="Les frais sont de 5200 DT."):
    return {"status": status, "question": "q", "language": language, "model_id": "smartcampus-qlora-chat",
            "response": texte, "mode": mode, "academic_intent": None, "facts": None, "latency_seconds": 6.2}


def test_generate_envoie_question_contexte_langue():
    recu = {}

    def handler(request):
        recu["path"] = request.url.path
        recu["json"] = httpx.Response(200, content=request.content).json()
        return httpx.Response(200, json=reponse_generate())

    resultat = client_avec(handler).generate("Quels sont les frais ?", "Les frais de formation sont de 5200 DT.", "fr")
    assert recu["path"] == "/generate"
    assert recu["json"] == {"question": "Quels sont les frais ?", "context": "Les frais de formation sont de 5200 DT.", "language": "fr"}
    assert resultat.response == "Les frais sont de 5200 DT."
    assert resultat.mode == "llm_free_generation"


def test_generate_contexte_vide_reponse_prudente():
    client = client_avec(lambda r: httpx.Response(200, json=reponse_generate(
        mode="missing_context", texte="Je ne dispose pas de cette information dans le contexte fourni.")))
    assert client.generate("Quels sont les frais ?", "", "fr").mode == "missing_context"


def test_generate_sujet_arabizi_non_couvert():
    client = client_avec(lambda r: httpx.Response(200, json=reponse_generate(
        language="arabizi", mode="controlled_arabizi_limited", status="unsupported_topic", texte="...")))
    assert client.generate("Win el campus?", "contexte", "arabizi").status == "unsupported_topic"


def test_generate_echec_502():
    client = client_avec(lambda r: httpx.Response(502, json={"detail": "Local generation failed"}))
    with pytest.raises(LLMBadResponseError):
        client.generate("q", "c", "fr")


def test_generate_reponse_invalide():
    client = client_avec(lambda r: httpx.Response(200, json={"status": "success"}))
    with pytest.raises(LLMBadResponseError):
        client.generate("q", "c", "fr")
