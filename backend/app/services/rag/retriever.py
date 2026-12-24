"""Recherche de passages (SA-53, Marwen) — interface + moteur simulé.

SimulatedRetriever : petit corpus de TEST et score par mots-clés (fr / en / arabizi).
Il respecte le contrat 6.4 pour que SA-54/SA-55 avancent avant la livraison de SA-53.
Le moteur réel est FaissRetriever (vector_retriever.py), choisi par RAG_RETRIEVER=faiss
(valeur par défaut) ; RAG_RETRIEVER=simulated garde le moteur simulé (démo sans documents).
"""
import json
import math
import re
import unicodedata
from abc import ABC, abstractmethod
from functools import lru_cache
from pathlib import Path

from app.services.rag.contract import Passage, SearchResult

CORPUS_TEST = Path(__file__).parent / "data" / "corpus_test.json"

MOTS_VIDES = {
    "le", "la", "les", "de", "des", "du", "un", "une", "et", "en", "est", "sont", "quel", "quels", "quelle",
    "quelles", "pour", "a", "au", "aux", "dans", "the", "of", "is", "are", "what", "how", "for", "in", "el",
    "fel", "fi", "mta3", "mte3", "chnowa", "chnoua", "je", "il", "faut", "do", "i", "my", "combien", "much",
    "quelle", "elli", "lazem", "much", "how",
}
# Quelques équivalences pour que la démo marche aussi en anglais et en Arabizi.
SYNONYMES = {
    "b9addech": ["frais", "total"], "soum": ["frais"], "flous": ["frais"],
    "prix": ["frais"], "cout": ["frais", "total"], "coute": ["frais", "total"], "tarif": ["frais"], "tarifs": ["frais"], "fees": ["frais"],
    "price": ["frais"], "cost": ["frais"], "todom": ["dure", "duree"], "duree": ["dure", "duree"], "duration": ["dure", "duree"],
    "long": ["dure", "duree"], "chourout": ["admission", "conditions"], "conditions": ["conditions", "admission"],
    "requirements": ["admission", "conditions"], "wra9": ["pieces", "fournir"], "documents": ["pieces", "fournir"],
    "papiers": ["pieces"], "bachelor": ["licence"],
}


def _mots(texte: str, synonymes: bool = False) -> list[str]:
    sans_accents = "".join(c for c in unicodedata.normalize("NFKD", texte.casefold()) if not unicodedata.combining(c))
    mots = [m for m in re.findall(r"[a-z0-9]+", sans_accents) if m not in MOTS_VIDES and len(m) > 1]
    if not synonymes:
        return mots
    etendus: list[str] = []
    for m in mots:
        # Côté question seulement : un mot qui a des synonymes est remplacé par eux (« fees » -> « frais »).
        etendus.extend(SYNONYMES.get(m, [m]))
    return etendus


class Retriever(ABC):
    name: str
    classement_final = False  # True : l'ordre renvoyé est celui d'un reranker, à ne pas retrier (SA-54)

    @abstractmethod
    def search(
        self, query: str, establishment_code: str | None = None, formation_id: str | None = None, top_k: int = 5
    ) -> SearchResult:
        """Renvoie les passages les plus pertinents, du meilleur au moins bon (contrat 6.4)."""


class SimulatedRetriever(Retriever):
    name = "simulated"

    # Un mot trouvé seulement dans le titre compte moins : le titre est partagé par
    # tous les morceaux d'un document (ex. « Fiche tarifs » sur le morceau « durée »).
    POIDS_TITRE = 0.3

    def __init__(self, passages: list[Passage] | None = None):
        if passages is None:
            passages = [Passage(score=0, **p) for p in json.loads(CORPUS_TEST.read_text(encoding="utf-8"))["passages"]]
        self.passages = passages
        self._contenus = [set(_mots(p.content)) for p in passages]
        self._titres = [set(_mots((p.title or "") + " " + (p.establishment_code or ""))) for p in passages]
        # Poids IDF : un mot présent partout (« licence ») pèse moins qu'un mot rare (« frais »).
        n = max(len(passages), 1)
        self._idf: dict[str, float] = {}
        for mots in self._contenus:
            for m in mots:
                self._idf[m] = self._idf.get(m, 0) + 1
        self._idf = {m: math.log(1 + n / df) for m, df in self._idf.items()}
        self._idf_max = math.log(1 + n)

    def _poids(self, mot: str) -> float:
        return self._idf.get(mot, self._idf_max)

    def search(self, query, establishment_code=None, formation_id=None, top_k=5):
        q = set(_mots(query, synonymes=True))
        if not q:
            return SearchResult(query=query, results=[])
        total = sum(self._poids(m) for m in q)
        resultats: list[Passage] = []
        for p, contenu, titre in zip(self.passages, self._contenus, self._titres):
            if establishment_code and (p.establishment_code or "").casefold() != establishment_code.casefold():
                continue
            if formation_id and p.formation_id != formation_id:
                continue
            gagne = sum(self._poids(m) for m in q & contenu)
            gagne += self.POIDS_TITRE * sum(self._poids(m) for m in (q & titre) - contenu)
            if gagne > 0:
                resultats.append(p.model_copy(update={"score": round(min(gagne / total, 1.0), 3)}))
        resultats.sort(key=lambda p: p.score, reverse=True)
        return SearchResult(query=query, results=resultats[:top_k])


@lru_cache
def get_retriever() -> Retriever:
    """Dépendance FastAPI : moteur choisi par RAG_RETRIEVER (« faiss », « avance », « corpus » ou « simulated »)."""
    from app.core.config import get_settings

    s = get_settings()
    choix = s.rag_retriever.strip().lower()
    if choix == "simulated":
        return SimulatedRetriever()
    if choix == "faiss":
        from app.services.rag.vector_retriever import FaissRetriever

        return FaissRetriever(base_publique=s.public_api_url, prefixe_api=s.api_prefix)
    if choix in ("avance", "corpus"):
        from app.services.rag.avance.retriever import creer_retriever_avance

        return creer_retriever_avance(choix, s)
    raise ValueError(f"RAG_RETRIEVER inconnu : {s.rag_retriever!r} (faiss, avance, corpus ou simulated).")
