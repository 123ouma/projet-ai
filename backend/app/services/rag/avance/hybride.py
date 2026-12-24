"""Recherche lexicale BM25 et fusion RRF avec la recherche dense.

La recherche dense comprend le sens, mais rate parfois un mot exact (« HCIA », « 5200 DT »,
« CCNA »). BM25 fait l'inverse. RRF (Reciprocal Rank Fusion) combine les deux classements avec
les RANGS, car un cosinus et un score BM25 ne sont pas sur la même échelle.
"""
import math
import re
import unicodedata
from collections import Counter, defaultdict

MOTS_VIDES = set(
    "a ai au aux avec ce ces cette comment dans de des du elle en est et eux il ils je la le les leur lui ma mais me "
    "mes mon ne nos notre nous on ou par pas pour qu que quel quelle quelles quels qui sa se ses son sont sur ta te tu "
    "un une vos votre vous y the of is are what how for in to and do i my".split()
)


def mots(texte: str) -> list[str]:
    """Minuscules, sans accents ni mots vides ; « -s / -x » final retiré (« masters » = « master »)."""
    sans_accents = "".join(c for c in unicodedata.normalize("NFKD", texte.casefold()) if not unicodedata.combining(c))
    resultat = []
    for m in re.findall(r"[^\W_]+", sans_accents):
        if m in MOTS_VIDES or (len(m) == 1 and not m.isdigit()):
            continue
        resultat.append(m[:-1] if len(m) > 3 and m[-1] in "sx" and not m[:-1].isdigit() else m)
    return resultat


class BM25:
    def __init__(self, textes: dict[str, str], k1: float = 1.5, b: float = 0.75):
        self.k1, self.b = k1, b
        self._postings: dict[str, dict[str, int]] = defaultdict(dict)
        self._longueurs: dict[str, int] = {}
        for cle, texte in textes.items():
            termes = mots(texte)
            self._longueurs[cle] = len(termes)
            for terme, n in Counter(termes).items():
                self._postings[terme][cle] = n
        self._moyenne = (sum(self._longueurs.values()) / len(self._longueurs)) if self._longueurs else 0.0

    def rechercher(self, question: str, k: int, autorises: set[str] | None = None) -> list[tuple[str, float]]:
        scores: dict[str, float] = defaultdict(float)
        n = len(self._longueurs)
        for terme in set(mots(question)):
            postings = self._postings.get(terme, {})
            idf = math.log(1 + (n - len(postings) + 0.5) / (len(postings) + 0.5))
            for cle, tf in postings.items():
                if autorises is None or cle in autorises:
                    norme = self.k1 * (1 - self.b + self.b * self._longueurs[cle] / (self._moyenne or 1))
                    scores[cle] += idf * tf * (self.k1 + 1) / (tf + norme)
        return sorted(scores.items(), key=lambda x: (-x[1], x[0]))[:k]


def fusion_rrf(classements: list[list[str]], k: int, constante: int = 60) -> list[tuple[str, float]]:
    """score(d) = somme sur les classements de 1 / (constante + rang). 60 = valeur de l'article d'origine."""
    scores: dict[str, float] = defaultdict(float)
    for classement in classements:
        for rang, cle in enumerate(classement, start=1):
            scores[cle] += 1 / (constante + rang)
    return sorted(scores.items(), key=lambda x: (-x[1], x[0]))[:k]
