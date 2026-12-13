"""SA-46 : charger des documents de TEST dans la base vectorielle et vérifier les filtres.

    python -m app.scripts.documents_test            # charge (si absents) + indexe + vérifie
    python -m app.scripts.documents_test --question "frais licence informatique IIT"

Documents (database/seeds/documents_test/, tous FICTIFS) :
- 3 documents publiés et publics  -> doivent être retrouvés ;
- 1 brouillon, 1 document interne, 1 document retiré -> ne doivent JAMAIS être retrouvés.

Les passages sont indexés directement (sans attendre le worker SA-49). Prérequis : migrations
appliquées et catalogue de démonstration chargé (python -m app.db.migrate --seed).
"""
import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import func, select

from app.core.config import get_settings
from app.core.database import SessionLocal
from app.models import Document, DocumentVersion, Etablissement
from app.services.vector import get_vector_index

DOSSIER = get_settings().seeds_dir / "documents_test"
# code -> (titre, établissement, type, statut, visibilité)
DOCUMENTS = {
    "TEST-IIT-TARIFS": ("[TEST] Fiche tarifs Licence informatique", "IIT", "tarifs", "publie", "public"),
    "TEST-IIT-ADMISSION": ("[TEST] Conditions d'admission Licence", "IIT", "admission", "publie", "public"),
    "TEST-ISB-MASTER": ("[TEST] Master management — frais", "ISB", "tarifs", "publie", "public"),
    "TEST-IIT-BROUILLON": ("[TEST] Brouillon tarifs non validés", "IIT", "tarifs", "brouillon", "public"),
    "TEST-IIT-INTERNE": ("[TEST] Note interne remises", "IIT", "tarifs", "publie", "interne"),
    "TEST-IIT-ANCIEN": ("[TEST] Ancienne fiche tarifs 2024", "IIT", "tarifs", "retire", "public"),
}
INTERDITS = {"TEST-IIT-BROUILLON", "TEST-IIT-INTERNE", "TEST-IIT-ANCIEN"}


def charger(db) -> list[Document]:
    index = get_vector_index()
    maintenant = datetime.now(timezone.utc)
    documents = []
    for code, (titre, etab, type_doc, statut, visibilite) in DOCUMENTS.items():
        document = db.scalar(select(Document).where(Document.code == code))
        if document is None:
            etab_id = db.scalar(select(Etablissement.id).where(func.lower(Etablissement.code) == etab.lower()))
            if etab_id is None:
                sys.exit(f"Établissement {etab} absent : lancer d'abord « python -m app.db.migrate --seed ».")
            document = Document(
                code=code, titre=titre, type_document=type_doc, etablissement_id=etab_id, langue="fr",
                visibilite=visibilite, statut=statut, version_courante=1,
                publie_le=maintenant if statut != "brouillon" else None,
                retire_le=maintenant if statut == "retire" else None,
                description="Document de test fictif (SA-46).",
            )
            db.add(document)
            db.flush()
            with (DOSSIER / f"{code}.md").open("rb") as flux:
                stocke = index.stockage.enregistrer(flux, f"{code}.md", document.id, 1)
            db.add(DocumentVersion(document_id=document.id, version=1, note="Document de test", **stocke.__dict__))
            db.commit()
            print(f"+ {code} ({statut}, {visibilite})")
        else:
            # Document déjà en base mais fichier absent (autre DOCUMENTS_DIR) : on le redépose.
            fichier = db.scalar(select(DocumentVersion).where(
                DocumentVersion.document_id == document.id, DocumentVersion.version == document.version_courante))
            if fichier is not None and not index.stockage.chemin_absolu(fichier.chemin).is_file():
                with (DOSSIER / f"{code}.md").open("rb") as flux:
                    stocke = index.stockage.enregistrer(flux, f"{code}.md", document.id, fichier.version)
                fichier.chemin, fichier.sha256, fichier.taille_octets = stocke.chemin, stocke.sha256, stocke.taille_octets
                db.commit()
                print(f"~ {code} : fichier redéposé")
        # On indexe TOUT, même les documents interdits : c'est la recherche qui doit les écarter.
        n = index.indexer_document(db, document)
        print(f"  {code} : {n} passage(s) indexé(s)")
        documents.append(document)
    return documents


def verifier(db, question: str) -> bool:
    index = get_vector_index()
    resultats = index.rechercher(db, question, k=10)
    print(f"\nQuestion : {question!r}  (index : {index.store.taille} vecteurs, modèle {index.embedder.name})")
    for r in resultats:
        print(f"  {r.score:.3f}  {r.document.code:<20} {r.chunk.contenu[:70]!r}")
    fuites = [r.document.code for r in resultats if r.document.code in INTERDITS]
    if fuites:
        print(f"ÉCHEC : documents non autorisés renvoyés : {sorted(set(fuites))}")
        return False
    print("OK : seuls des documents publiés et publics sont renvoyés.")
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--question", default="Quels sont les frais de scolarité de la licence informatique à l'IIT ?")
    args = parser.parse_args(argv)
    if not Path(DOSSIER).is_dir():
        sys.exit(f"Dossier introuvable : {DOSSIER}")
    with SessionLocal() as db:
        charger(db)
        return 0 if verifier(db, args.question) else 1


if __name__ == "__main__":
    sys.exit(main())
