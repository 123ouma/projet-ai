"""Reranking par Cross-Encoder.

Le bi-encodeur (MiniLM, bge-m3) encode la question et le passage séparément : rapide, mais
approximatif. Le Cross-Encoder lit la paire (question, passage) ensemble : plus précis, mais
trop lent pour tout le corpus. On ne l'applique donc qu'aux 10 premiers candidats.
"""
import math
import threading
from abc import ABC, abstractmethod

MODELE_PAR_DEFAUT = "cross-encoder/mmarco-mMiniLMv2-L12-H384-v1"  # multilingue, dont le français


class Reranker(ABC):
    name: str

    @abstractmethod
    def noter(self, question: str, textes: list[str]) -> list[float]:
        """Une note dans [0, 1] par texte (plus haut = plus pertinent)."""


class CrossEncoderReranker(Reranker):
    def __init__(self, modele: str = MODELE_PAR_DEFAUT, max_length: int = 512, device: str | None = None):
        self.name = f"ce:{modele}"
        self._config = (modele, max_length, device)
        self._modele = None
        self._verrou = threading.Lock()

    def charger(self) -> "CrossEncoderReranker":
        with self._verrou:
            if self._modele is None:
                from sentence_transformers import CrossEncoder  # dépendance facultative : requirements-rerank.txt

                modele, max_length, device = self._config
                self._modele = CrossEncoder(modele, max_length=max_length, device=device)
        return self

    def noter(self, question, textes):
        if not textes:
            return []
        self.charger()
        import torch

        paires, identite = [(question, t) for t in textes], torch.nn.Identity()
        try:
            logits = self._modele.predict(paires, activation_fn=identite, show_progress_bar=False)
        except TypeError:  # sentence-transformers < 4
            logits = self._modele.predict(paires, activation_fct=identite, show_progress_bar=False)
        return [1 / (1 + math.exp(-max(-60.0, min(60.0, float(x))))) for x in logits]
