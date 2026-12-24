"""SA-41 : stockage des fichiers des documents officiels sur disque.

Architecture SA-4 §5 : les fichiers sont dans un répertoire dédié (volume persistant en Docker),
PostgreSQL ne garde que les métadonnées et le chemin relatif.

Formats acceptés : PDF, Word (.docx), texte brut et Markdown (ceux que l'indexation SA-49 sait lire).
"""
import hashlib
import os
import re
import tempfile
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

FORMATS = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".txt": "text/plain",
    ".md": "text/markdown",
}
BLOC = 1024 * 1024


class FichierInvalide(ValueError):
    """Fichier refusé (format, taille, contenu vide)."""


@dataclass(frozen=True)
class FichierStocke:
    chemin: str  # relatif à la racine du stockage
    nom_fichier: str
    type_mime: str
    taille_octets: int
    sha256: str


def nom_propre(nom: str) -> str:
    """Nom de fichier sans chemin ni caractère spécial (« ../Fiche tarifs é.pdf » -> « Fiche_tarifs_e.pdf »)."""
    nom = Path(nom.replace("\\", "/")).name
    nom = unicodedata.normalize("NFKD", nom).encode("ascii", "ignore").decode()
    nom = re.sub(r"[^A-Za-z0-9._-]+", "_", nom).strip("._")
    return nom[:120] or "document"


class StockageDocuments:
    def __init__(self, racine: Path, taille_max_octets: int):
        self.racine = Path(racine)
        self.taille_max = taille_max_octets

    def chemin_absolu(self, chemin_relatif: str) -> Path:
        chemin = (self.racine / chemin_relatif).resolve()
        if self.racine.resolve() not in chemin.parents:
            raise FichierInvalide("Chemin de fichier invalide.")
        return chemin

    def enregistrer(self, flux: BinaryIO, nom_original: str, document_id: int, version: int) -> FichierStocke:
        nom = nom_propre(nom_original or "")
        extension = Path(nom).suffix.lower()
        if extension not in FORMATS:
            raise FichierInvalide(f"Format non accepté ({extension or 'sans extension'}) : PDF, DOCX, TXT ou MD uniquement.")

        dossier = self.racine / str(document_id)
        dossier.mkdir(parents=True, exist_ok=True)
        empreinte = hashlib.sha256()
        taille = 0
        debut = b""
        # Écriture dans un fichier temporaire du même dossier, puis renommage atomique.
        fd, temporaire = tempfile.mkstemp(dir=dossier, suffix=".part")
        try:
            with os.fdopen(fd, "wb") as sortie:
                while bloc := flux.read(BLOC):
                    taille += len(bloc)
                    if taille > self.taille_max:
                        raise FichierInvalide(f"Fichier trop volumineux (max {self.taille_max // BLOC} Mo).")
                    if len(debut) < 8:
                        debut += bloc[:8]
                    empreinte.update(bloc)
                    sortie.write(bloc)
            if taille == 0:
                raise FichierInvalide("Le fichier est vide.")
            if extension == ".pdf" and not debut.startswith(b"%PDF-"):
                raise FichierInvalide("Le fichier n'est pas un PDF valide.")
            if extension == ".docx" and not debut.startswith(b"PK"):
                raise FichierInvalide("Le fichier n'est pas un document Word (.docx) valide.")
            sha = empreinte.hexdigest()
            relatif = f"{document_id}/v{version}-{sha[:8]}{extension}"
            os.replace(temporaire, self.racine / relatif)
        except BaseException:
            Path(temporaire).unlink(missing_ok=True)
            raise
        return FichierStocke(relatif, nom, FORMATS[extension], taille, sha)

    def supprimer(self, chemin_relatif: str) -> None:
        try:
            self.chemin_absolu(chemin_relatif).unlink(missing_ok=True)
        except FichierInvalide:
            pass

    def supprimer_dossier(self, document_id: int) -> None:
        dossier = self.racine / str(document_id)
        if dossier.is_dir():
            for f in dossier.iterdir():
                f.unlink(missing_ok=True)
            dossier.rmdir()


def get_stockage() -> StockageDocuments:
    """Dépendance FastAPI (remplaçable dans les tests)."""
    from app.core.config import get_settings

    s = get_settings()
    return StockageDocuments(s.documents_dir, s.documents_max_mb * BLOC)
