"""SA-46 : calcul des embeddings (vecteurs) des passages et des questions.

Trois fournisseurs, choisis par EMBEDDING_PROVIDER :

- « ollama »  : modèle d'embedding servi par Ollama (déjà utilisé pour le LLM, SA-36).
                Recommandé : bge-m3 (multilingue fr / en / ar).  ollama pull bge-m3
- « sentence_transformers » : modèle local Hugging Face (pip install sentence-transformers),
                ex. paraphrase-multilingual-MiniLM-L12-v2. Lourd (PyTorch) : facultatif.
- « hashing » : vecteurs calculés à partir des mots (sans modèle, sans réseau). Sert aux tests
                et au développement ; ce n'est PAS une recherche sémantique.

Tous les vecteurs sont normalisés (norme 1) : le produit scalaire FAISS = similarité cosinus.
"""
import hashlib
import math
import re
import unicodedata
from abc import ABC, abstractmethod

import httpx
import numpy as np


class EmbeddingError(RuntimeError):
    """Le service d'embedding est injoignable ou a renvoyé une réponse invalide."""


def normaliser(vecteurs: np.ndarray) -> np.ndarray:
    vecteurs = np.asarray(vecteurs, dtype="float32")
    if vecteurs.ndim == 1:
        vecteurs = vecteurs.reshape(1, -1)
    normes = np.linalg.norm(vecteurs, axis=1, keepdims=True)
    normes[normes == 0] = 1.0
    return np.ascontiguousarray(vecteurs / normes, dtype="float32")


class Embedder(ABC):
    """Interface commune. `name` est enregistré avec l'index FAISS : changer de modèle
    impose de reconstruire l'index (python -m app.workers.indexer --rebuild)."""

    name: str
    dim: int

    def __init__(self, query_prefix: str = "", passage_prefix: str = ""):
        # Certains modèles attendent un préfixe (ex. e5 : « query: » / « passage: »).
        self.query_prefix = query_prefix
        self.passage_prefix = passage_prefix

    @abstractmethod
    def _embed(self, textes: list[str]) -> np.ndarray:
        """Vecteurs bruts, une ligne par texte."""

    def embed_passages(self, textes: list[str]) -> np.ndarray:
        if not textes:
            return np.zeros((0, self.dim), dtype="float32")
        return normaliser(self._embed([self.passage_prefix + t for t in textes]))

    def embed_query(self, question: str) -> np.ndarray:
        return normaliser(self._embed([self.query_prefix + question]))[0]


# ---------- Hashing (tests / développement) ----------
_MOT = re.compile(r"[a-z0-9]+")


def _mots(texte: str) -> list[str]:
    sans_accents = "".join(c for c in unicodedata.normalize("NFKD", texte.casefold()) if not unicodedata.combining(c))
    return [m for m in _MOT.findall(sans_accents) if len(m) > 1]


class HashingEmbedder(Embedder):
    """Sac de mots haché (mots + paires de mots), pondération sous-linéaire. Déterministe."""

    def __init__(self, dim: int = 512, **kw):
        super().__init__(**kw)
        if dim < 16:
            raise ValueError("EMBEDDING_DIM doit être >= 16.")
        self.dim = dim
        self.name = f"hashing-{dim}"

    def _indice(self, jeton: str) -> tuple[int, float]:
        h = hashlib.blake2b(jeton.encode(), digest_size=8).digest()
        n = int.from_bytes(h, "little")
        return n % self.dim, 1.0 if (n >> 63) & 1 else -1.0

    def _embed(self, textes: list[str]) -> np.ndarray:
        sortie = np.zeros((len(textes), self.dim), dtype="float32")
        for i, texte in enumerate(textes):
            mots = _mots(texte)
            compte: dict[str, int] = {}
            for jeton in mots + [f"{a}_{b}" for a, b in zip(mots, mots[1:])]:
                compte[jeton] = compte.get(jeton, 0) + 1
            for jeton, n in compte.items():
                j, signe = self._indice(jeton)
                poids = 0.5 if "_" in jeton else 1.0
                sortie[i, j] += signe * poids * (1 + math.log(n))
        return sortie


# ---------- Ollama ----------
class OllamaEmbedder(Embedder):
    """POST {url}/api/embed  {"model": ..., "input": [...]}  ->  {"embeddings": [[...], ...]}"""

    def __init__(self, url: str, model: str, timeout: float = 60.0, batch: int = 32, **kw):
        super().__init__(**kw)
        self.url = url.rstrip("/")
        self.model = model
        self.name = f"ollama:{model}"
        self.batch = batch
        self._client = httpx.Client(timeout=timeout)
        self._dim: int | None = None

    @property
    def dim(self) -> int:  # type: ignore[override]
        if self._dim is None:
            self._dim = int(self._embed(["dimension"]).shape[1])
        return self._dim

    def _embed(self, textes: list[str]) -> np.ndarray:
        lignes: list[list[float]] = []
        for i in range(0, len(textes), self.batch):
            try:
                r = self._client.post(f"{self.url}/api/embed", json={"model": self.model, "input": textes[i : i + self.batch]})
            except httpx.HTTPError as exc:
                raise EmbeddingError(f"Ollama injoignable ({self.url}) : {exc}") from exc
            if r.status_code != 200:
                raise EmbeddingError(f"Ollama a répondu {r.status_code} : {r.text[:200]}")
            vecteurs = r.json().get("embeddings")
            if not isinstance(vecteurs, list) or len(vecteurs) != len(textes[i : i + self.batch]):
                raise EmbeddingError("Réponse d'embedding invalide (champ « embeddings »).")
            lignes.extend(vecteurs)
        sortie = np.asarray(lignes, dtype="float32")
        self._dim = int(sortie.shape[1])
        return sortie


# ---------- sentence-transformers (facultatif) ----------
class SentenceTransformerEmbedder(Embedder):
    def __init__(self, model: str, **kw):
        super().__init__(**kw)
        try:
            from sentence_transformers import SentenceTransformer
        except ImportError as exc:  # pragma: no cover - dépendance facultative
            raise EmbeddingError("pip install sentence-transformers pour EMBEDDING_PROVIDER=sentence_transformers") from exc
        self._modele = SentenceTransformer(model)
        self.dim = int(self._modele.get_sentence_embedding_dimension())
        self.name = f"st:{model}"

    def _embed(self, textes: list[str]) -> np.ndarray:
        return np.asarray(self._modele.encode(textes, batch_size=32, show_progress_bar=False), dtype="float32")


def creer_embedder(provider: str, model: str, dim: int = 512, url: str = "", timeout: float = 60.0,
                   query_prefix: str = "", passage_prefix: str = "") -> Embedder:
    kw = {"query_prefix": query_prefix, "passage_prefix": passage_prefix}
    provider = provider.strip().lower()
    if provider == "hashing":
        return HashingEmbedder(dim, **kw)
    if provider == "ollama":
        return OllamaEmbedder(url, model, timeout, **kw)
    if provider in ("sentence_transformers", "st"):
        return SentenceTransformerEmbedder(model, **kw)
    raise ValueError(f"EMBEDDING_PROVIDER inconnu : {provider!r} (hashing, ollama, sentence_transformers).")
