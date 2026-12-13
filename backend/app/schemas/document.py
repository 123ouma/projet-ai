"""Schémas des documents officiels (SA-41)."""
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, field_validator

TypeDocument = Literal["brochure", "reglement", "tarifs", "admission", "calendrier", "programme", "autre"]
Statut = Literal["brouillon", "publie", "retire"]
Visibilite = Literal["public", "interne"]
Langue = Literal["fr", "en", "ar"]
CODE_PATTERN = r"^[A-Z0-9][A-Z0-9_-]*$"


class DocumentVersionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    version: int
    nom_fichier: str
    type_mime: str
    taille_octets: int
    sha256: str
    note: str | None
    created_at: datetime


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    code: str
    titre: str
    type_document: TypeDocument
    etablissement_code: str | None
    formation_id: int | None
    langue: Langue
    visibilite: Visibilite
    statut: Statut
    version_courante: int
    source_url: str | None
    description: str | None
    created_at: datetime
    updated_at: datetime
    publie_le: datetime | None
    retire_le: datetime | None


class DocumentDetail(DocumentOut):
    versions: list[DocumentVersionOut]


class DocumentUpdate(BaseModel):
    """Modification des informations (pas du fichier : voir POST /documents/{id}/versions)."""

    model_config = ConfigDict(extra="forbid")

    titre: str | None = Field(None, min_length=1, max_length=300)
    type_document: TypeDocument | None = None
    etablissement_code: str | None = Field(None, max_length=10)
    formation_id: int | None = None
    langue: Langue | None = None
    visibilite: Visibilite | None = None
    source_url: HttpUrl | None = None
    description: str | None = Field(None, max_length=2000)

    @field_validator("titre")
    @classmethod
    def titre_non_vide(cls, v: str | None) -> str | None:
        if v is not None and not v.strip():
            raise ValueError("Le titre ne peut pas être vide.")
        return v.strip() if v else v


class DocumentChangeOut(BaseModel):
    """Une ligne du journal des changements (SA-48)."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    document_id: int
    document_code: str
    operation: Literal["INSERT", "UPDATE", "DELETE"]
    type_changement: Literal["ajout", "modification", "nouvelle_version", "publication", "retrait", "suppression"]
    ancien_statut: str | None
    nouveau_statut: str | None
    ancienne_version: int | None
    nouvelle_version: int | None
    champs_modifies: list[str]
    indexation_requise: bool
    created_at: datetime
    traite_le: datetime | None
