"""Schémas de l'intégration LLM (SA-36).

Ils reprennent le contrat du service LLM local d'Oumayma (RC3 : Qwen2.5-1.5B QLoRA via Ollama,
POST /understand et POST /generate). Si le modèle change, ce contrat ne change pas.
"""
from typing import Literal

from pydantic import BaseModel, Field

Language = Literal["fr", "en", "arabizi"]
Intent = Literal["orientation", "information", "registration", "confirm", "reschedule", "cancel", "unclear"]


class UnderstandIn(BaseModel):
    message: str = Field(min_length=1, max_length=600, description="Message de l'étudiant (600 caractères max, limite du service LLM)")
    language: Language = Field(
        default="fr",
        description="Langue du message : fr, en ou arabizi (fournie par le frontend, pas de détection automatique)",
    )


class UnderstandOut(BaseModel):
    """Résultat de la compréhension de la demande (extraction structurée, pas une réponse factuelle)."""

    intent: Intent
    budget_dt: int | None = Field(description="Budget en dinars tunisiens, sinon null")
    online: bool | None = Field(description="Préférence pour une formation en ligne, sinon null")
    normalized_message: str
    language: str
    pipeline_version: str
    model_id: str
    mock: bool = Field(description="true = réponse factice du mode mock, jamais une vraie inférence")


class GenerateOut(BaseModel):
    """Réponse rédigée par le LLM à partir d'un contexte (POST /generate du service RC3)."""

    status: str = Field(description="success, ou unsupported_topic pour un sujet Arabizi non couvert")
    response: str
    mode: str = Field(description="llm_free_generation, controlled_arabizi_v4, missing_context…")
    language: str
    model_id: str
    latency_seconds: float | None = None


class LLMHealthOut(BaseModel):
    reachable: bool
    status: str | None = None
    model: str | None = None
    mock: bool | None = None


# ---------- SA-37 : dialogue avec historique ----------
class ProfilOut(BaseModel):
    """Profil cumulé sur toute la conversation : une valeur connue n'est pas oubliée
    si le message suivant ne la répète pas (ex. budget donné au premier message)."""

    intent: Intent | None = Field(description="Intention du dernier message")
    budget_dt: int | None = Field(description="Dernier budget connu dans la conversation")
    online: bool | None = Field(description="Dernière préférence en ligne connue")


class ChatOut(BaseModel):
    session_id: str
    understanding: UnderstandOut = Field(description="Ce que le LLM a compris du message actuel")
    profil: ProfilOut
    history_sent: int = Field(description="Nombre de messages précédents envoyés au LLM")
