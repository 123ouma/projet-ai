"""Journal des changements des documents (SA-48). Reflète 006_document_changes.sql.

Les lignes sont écrites par le trigger PostgreSQL trg_documents_changes, jamais par Python.
"""
from datetime import datetime

from sqlalchemy import ARRAY, BigInteger, Boolean, DateTime, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class DocumentChange(Base):
    __tablename__ = "document_changes"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    document_id: Mapped[int] = mapped_column(Integer)
    document_code: Mapped[str] = mapped_column(String(60))
    operation: Mapped[str] = mapped_column(String(6))
    type_changement: Mapped[str] = mapped_column(String(20))
    ancien_statut: Mapped[str | None] = mapped_column(String(10))
    nouveau_statut: Mapped[str | None] = mapped_column(String(10))
    ancienne_version: Mapped[int | None] = mapped_column(Integer)
    nouvelle_version: Mapped[int | None] = mapped_column(Integer)
    champs_modifies: Mapped[list[str]] = mapped_column(ARRAY(Text))
    indexation_requise: Mapped[bool] = mapped_column(Boolean)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    traite_le: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
