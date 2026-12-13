"""Schémas du suivi de l'indexation (SA-49 / SA-50)."""
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict


class JobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    document_id: int
    document_code: str
    action: Literal["indexer", "retirer"]
    version: int | None
    statut: Literal["en_attente", "en_cours", "termine", "echoue"]
    force: bool
    tentatives: int
    passages: int | None
    erreur: str | None
    prochain_essai_le: datetime
    created_at: datetime
    demarre_le: datetime | None
    termine_le: datetime | None


class EtatDocument(BaseModel):
    document_id: int
    etat: Literal["indexe", "non_indexe", "en_attente", "en_cours", "echoue"]
    passages: int
    version_indexee: int | None
    dernier_traitement: JobOut | None


class EtatGlobal(BaseModel):
    traitements: dict[str, int]
    changements_non_traites: int
    passages: int
    vecteurs_faiss: int | None
    modele_embedding: str | None
    erreur_index: str | None = None
