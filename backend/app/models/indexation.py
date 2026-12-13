"""Traitements d'indexation (SA-49). Reflète 007_indexation_jobs.sql."""
from datetime import datetime

from sqlalchemy import BigInteger, Boolean, DateTime, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class IndexationJob(Base):
    __tablename__ = "indexation_jobs"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    document_id: Mapped[int] = mapped_column(Integer)
    document_code: Mapped[str] = mapped_column(String(60))
    action: Mapped[str] = mapped_column(String(10))
    version: Mapped[int | None] = mapped_column(Integer)
    statut: Mapped[str] = mapped_column(String(10), server_default="en_attente")
    force: Mapped[bool] = mapped_column(Boolean, server_default="false")
    tentatives: Mapped[int] = mapped_column(Integer, server_default="0")
    passages: Mapped[int | None] = mapped_column(Integer)
    erreur: Mapped[str | None] = mapped_column(Text)
    prochain_essai_le: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    demarre_le: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    termine_le: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
