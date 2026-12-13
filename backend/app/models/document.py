"""Modèles ORM des documents officiels (SA-41). Reflètent 004_documents.sql."""
from datetime import datetime

from sqlalchemy import BigInteger, DateTime, ForeignKey, Integer, SmallInteger, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.catalog import Etablissement


class Document(Base):
    __tablename__ = "documents"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(String(60), unique=True)
    titre: Mapped[str] = mapped_column(Text)
    type_document: Mapped[str] = mapped_column(String(20), server_default="autre")
    etablissement_id: Mapped[int | None] = mapped_column(SmallInteger, ForeignKey("etablissements.id"))
    formation_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("formations.id"))
    langue: Mapped[str] = mapped_column(String(5), server_default="fr")
    visibilite: Mapped[str] = mapped_column(String(10), server_default="public")
    statut: Mapped[str] = mapped_column(String(10), server_default="brouillon")
    version_courante: Mapped[int] = mapped_column(Integer, server_default="1")
    source_url: Mapped[str | None] = mapped_column(Text)
    description: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    publie_le: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    retire_le: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    etablissement: Mapped[Etablissement | None] = relationship(lazy="joined")
    versions: Mapped[list["DocumentVersion"]] = relationship(
        back_populates="document", order_by="DocumentVersion.version", cascade="all, delete-orphan"
    )

    @property
    def etablissement_code(self) -> str | None:
        return self.etablissement.code if self.etablissement else None

    def version(self, numero: int | None = None) -> "DocumentVersion | None":
        numero = numero or self.version_courante
        return next((v for v in self.versions if v.version == numero), None)


class DocumentVersion(Base):
    __tablename__ = "document_versions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"))
    version: Mapped[int] = mapped_column(Integer)
    nom_fichier: Mapped[str] = mapped_column(Text)
    type_mime: Mapped[str] = mapped_column(String(100))
    taille_octets: Mapped[int] = mapped_column(BigInteger)
    sha256: Mapped[str] = mapped_column(String(64))
    chemin: Mapped[str] = mapped_column(Text)
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    document: Mapped[Document] = relationship(back_populates="versions")
