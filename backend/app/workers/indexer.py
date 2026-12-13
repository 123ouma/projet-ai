"""SA-49 : worker d'indexation (synchronisation PostgreSQL -> FAISS).

    python -m app.workers.indexer                   # tourne en continu (toutes les INDEXER_POLL_SECONDS)
    python -m app.workers.indexer --once            # un seul passage, puis s'arrête (cron, tests)
    python -m app.workers.indexer --rebuild         # reconstruit l'index FAISS depuis PostgreSQL
    python -m app.workers.indexer --reindexer-tout  # réindexe tous les documents (changement de modèle...)
    python -m app.workers.indexer --verifier        # compare PostgreSQL et FAISS (SA-50)

En Docker : service « worker » de docker-compose.yml (même image que l'API).
"""
import argparse
import logging
import signal
import sys
import time

from app.core.config import get_settings
from app.core.database import SessionLocal
from app.services import indexing
from app.services.vector.index import VectorIndex, creer_store, get_embedder

logger = logging.getLogger("smartcampus.worker")


def _index(charger: bool = True) -> VectorIndex:
    from app.services.documents import get_stockage

    s = get_settings()
    return VectorIndex(creer_store(charger), get_embedder(), get_stockage(), s.chunk_size, s.chunk_overlap)


def _index_avec_attente(intervalle: float, boucle_infinie: bool) -> VectorIndex:
    """En mode continu, attend que le service d'embedding réponde (ex. Ollama pas encore lancé)
    au lieu de s'arrêter. Un index incompatible (autre modèle) reste une erreur immédiate."""
    from app.services.vector import EmbeddingError

    attente = max(intervalle, 5.0)
    while True:
        try:
            return _index()
        except EmbeddingError as exc:
            if not boucle_infinie:
                raise
            logger.warning("Service d'embedding indisponible (%s) : nouvel essai dans %.0f s", exc, attente)
            time.sleep(attente)
            attente = min(attente * 2, 300)


def un_passage(index: VectorIndex) -> indexing.Bilan:
    with SessionLocal() as db:
        return indexing.traiter(db, index, max_jobs=get_settings().indexer_lot)


def boucle(index: VectorIndex, intervalle: float) -> None:
    arret = {"demande": False}

    def arreter(*_):
        logger.info("Arrêt demandé : fin du traitement en cours puis sortie.")
        arret["demande"] = True

    signal.signal(signal.SIGTERM, arreter)
    signal.signal(signal.SIGINT, arreter)
    logger.info("Worker d'indexation démarré (modèle %s, %s vecteurs).", index.embedder.name, index.store.taille)
    while not arret["demande"]:
        try:
            bilan = un_passage(index)
            if bilan.changements or bilan.traitements:
                logger.info("%s changement(s), %s terminé(s), %s échoué(s), %s reporté(s)",
                            bilan.changements, bilan.termines, bilan.echoues, bilan.reportes)
                continue  # il reste peut-être du travail : on enchaîne sans attendre
        except Exception:  # noqa: BLE001 - base indisponible, etc. : on réessaie au prochain tour
            logger.exception("Erreur du worker, nouvel essai dans %s s", intervalle)
        for _ in range(int(intervalle * 10)):
            if arret["demande"]:
                break
            time.sleep(0.1)


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    parser = argparse.ArgumentParser(description="Worker d'indexation SmartCampus (FAISS)")
    groupe = parser.add_mutually_exclusive_group()
    groupe.add_argument("--once", action="store_true", help="un seul passage puis sortie")
    groupe.add_argument("--rebuild", action="store_true", help="reconstruire l'index FAISS depuis PostgreSQL")
    groupe.add_argument("--reindexer-tout", action="store_true", help="réindexer tous les documents")
    groupe.add_argument("--verifier", action="store_true", help="vérifier la cohérence PostgreSQL / FAISS")
    parser.add_argument("--intervalle", type=float, default=None, help="secondes entre deux passages")
    args = parser.parse_args(argv)

    if args.rebuild:
        index = _index(charger=False)  # ignore un index incompatible (autre modèle)
        with SessionLocal() as db:
            n = index.reconstruire(db)
        print(f"Index FAISS reconstruit : {n} vecteur(s) ({index.embedder.name}).")
        return 0
    index = _index_avec_attente(args.intervalle or get_settings().indexer_poll_seconds, boucle_infinie=not (
        args.once or args.reindexer_tout or args.verifier))
    if args.reindexer_tout:
        with SessionLocal() as db:
            n = indexing.reindexer_tout(db)
        print(f"{n} document(s) mis en file ; le worker les traitera.")
        return 0
    if args.verifier:
        with SessionLocal() as db:
            rapport = indexing.verifier_coherence(db, index)
        for cle, valeur in rapport.items():
            print(f"{cle:<22} {valeur}")
        if not rapport["coherent"]:
            print("Incohérence : lancer « python -m app.workers.indexer --rebuild ».")
        return 0 if rapport["coherent"] else 1
    if args.once:
        bilan = un_passage(index)
        print(f"{bilan.changements} changement(s) lu(s), {bilan.termines} traitement(s) terminé(s), {bilan.echoues} échoué(s).")
        return 1 if bilan.echoues else 0
    boucle(index, args.intervalle or get_settings().indexer_poll_seconds)
    return 0


if __name__ == "__main__":
    sys.exit(main())
