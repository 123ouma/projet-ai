"""SA-46 : base de données vectorielle FAISS.

- Index exact IndexFlatIP (produit scalaire sur vecteurs normalisés = cosinus), enveloppé dans
  IndexIDMap2 : chaque vecteur porte l'identifiant de sa ligne dans document_chunks (PostgreSQL).
- Stockage : VECTOR_INDEX_DIR/index.faiss + meta.json (modèle d'embedding, dimension).
  Écriture atomique (fichier temporaire puis renommage) : l'API lit pendant que le worker écrit.
- PostgreSQL reste la référence (texte, métadonnées, embeddings) : l'index FAISS peut toujours
  être reconstruit à partir de document_chunks (python -m app.workers.indexer --rebuild).
- Un seul écrivain : le worker d'indexation (verrou PostgreSQL, SA-49). L'API ne fait que lire
  et recharge l'index quand le fichier a changé.
"""
import json
import os
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path

import faiss
import numpy as np


class IndexIncompatible(RuntimeError):
    """L'index sur disque a été construit avec un autre modèle d'embedding ou une autre dimension."""


class FaissStore:
    INDEX = "index.faiss"
    META = "meta.json"

    def __init__(self, dossier: Path, dim: int, modele: str):
        self.dossier = Path(dossier)
        self.dim = dim
        self.modele = modele
        self._verrou = threading.RLock()
        self._index = self._vide()
        self._signature: tuple[int, int] | None = None  # (mtime_ns, taille) du fichier chargé

    def _vide(self) -> faiss.IndexIDMap2:
        return faiss.IndexIDMap2(faiss.IndexFlatIP(self.dim))

    @property
    def chemin_index(self) -> Path:
        return self.dossier / self.INDEX

    @property
    def taille(self) -> int:
        with self._verrou:
            return int(self._index.ntotal)

    # ---------- Lecture / écriture disque ----------
    def _signature_disque(self) -> tuple[int, int] | None:
        try:
            st = self.chemin_index.stat()
        except FileNotFoundError:
            return None
        return st.st_mtime_ns, st.st_size

    def charger(self) -> "FaissStore":
        """Charge l'index depuis le disque (index vide s'il n'existe pas encore)."""
        with self._verrou:
            signature = self._signature_disque()
            if signature is None:
                self._index, self._signature = self._vide(), None
                return self
            meta_path = self.dossier / self.META
            meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}
            if meta.get("modele") not in (None, self.modele) or meta.get("dim") not in (None, self.dim):
                raise IndexIncompatible(
                    f"Index construit avec {meta.get('modele')} (dim {meta.get('dim')}), "
                    f"configuration actuelle {self.modele} (dim {self.dim}) : "
                    "lancer « python -m app.workers.indexer --rebuild »."
                )
            index = faiss.read_index(str(self.chemin_index))
            if index.d != self.dim:
                raise IndexIncompatible(f"Dimension de l'index {index.d} ≠ {self.dim}.")
            self._index, self._signature = index, signature
            return self

    def recharger_si_modifie(self) -> bool:
        """Côté API : recharge si le worker a écrit une nouvelle version de l'index."""
        if self._signature_disque() == self._signature:
            return False
        self.charger()
        return True

    def sauvegarder(self) -> None:
        with self._verrou:
            self.dossier.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=self.dossier, suffix=".faiss.part")
            os.close(fd)
            try:
                faiss.write_index(self._index, tmp)
                os.replace(tmp, self.chemin_index)
            except BaseException:
                Path(tmp).unlink(missing_ok=True)
                raise
            meta = {
                "modele": self.modele,
                "dim": self.dim,
                "vecteurs": int(self._index.ntotal),
                "mis_a_jour": datetime.now(timezone.utc).isoformat(),
            }
            fd, tmp = tempfile.mkstemp(dir=self.dossier, suffix=".json.part")
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(meta, f, indent=2)
            os.replace(tmp, self.dossier / self.META)
            self._signature = self._signature_disque()

    # ---------- Modification ----------
    def ajouter(self, ids: list[int], vecteurs: np.ndarray) -> None:
        if not ids:
            return
        vecteurs = np.ascontiguousarray(vecteurs, dtype="float32")
        if vecteurs.shape != (len(ids), self.dim):
            raise ValueError(f"Vecteurs de forme {vecteurs.shape}, attendu ({len(ids)}, {self.dim}).")
        identifiants = np.asarray(ids, dtype="int64")
        with self._verrou:
            # Pas de doublon : un id déjà présent est d'abord retiré (relance d'un traitement, SA-50).
            self._index.remove_ids(identifiants)
            self._index.add_with_ids(vecteurs, identifiants)

    def supprimer(self, ids: list[int]) -> int:
        if not ids:
            return 0
        with self._verrou:
            return int(self._index.remove_ids(np.asarray(ids, dtype="int64")))

    def reconstruire(self, ids: list[int], vecteurs: np.ndarray) -> None:
        with self._verrou:
            self._index = self._vide()
            self.ajouter(ids, vecteurs)

    def contient(self, identifiant: int) -> bool:
        with self._verrou:
            try:
                self._index.reconstruct(int(identifiant))
                return True
            except RuntimeError:
                return False

    # ---------- Recherche ----------
    def cosinus(self, vecteur: np.ndarray, ids: list[int]) -> list[float]:
        """Cosinus exact entre la question et des passages précis (ex. trouvés par BM25)."""
        requete = np.asarray(vecteur, dtype="float32").reshape(-1)
        with self._verrou:
            return [float(self._index.reconstruct(int(i)) @ requete) for i in ids]

    def rechercher(self, vecteur: np.ndarray, k: int, autorises: list[int] | None = None) -> list[tuple[int, float]]:
        """Les k vecteurs les plus proches : [(chunk_id, score cosinus)], du meilleur au moins bon.

        `autorises` restreint la recherche à ces identifiants (documents publiés et publics,
        filtres établissement / formation) : le filtre est appliqué PENDANT la recherche,
        donc on obtient bien k résultats autorisés s'il en existe.
        """
        if k <= 0:
            return []
        requete = np.ascontiguousarray(np.asarray(vecteur, dtype="float32").reshape(1, -1))
        with self._verrou:
            if self._index.ntotal == 0:
                return []
            params = None
            if autorises is not None:
                if not autorises:
                    return []
                params = faiss.SearchParameters(sel=faiss.IDSelectorBatch(np.asarray(autorises, dtype="int64")))
            scores, ids = self._index.search(requete, min(k, int(self._index.ntotal)), params=params)
        return [(int(i), float(s)) for i, s in zip(ids[0], scores[0]) if i != -1]
