"""Pipeline de recherche avancée : récupération -> fusion -> reranking -> Top-K -> parent.

    question ──► dense (FAISS) ─┐
             └─► BM25 ──────────┴─ RRF ─► Top-10 ─► Cross-Encoder ─► Top-3 ─► extrait du parent

Le pipeline ne connaît ni PostgreSQL ni le corpus V4 : il parle à une `SourcePassages`. Les mêmes
stratégies sont donc évaluées dans Colab et exécutées par l'API.
"""
import logging
import re
import time
import unicodedata
from abc import ABC, abstractmethod
from dataclasses import dataclass, field, replace

from app.services.rag.avance.hybride import fusion_rrf
from app.services.rag.avance.reranker import Reranker

logger = logging.getLogger("smartcampus.rag")

MODES = ("dense", "lexical", "hybride")
ETABLISSEMENTS = ("IIT", "ISB", "ISA", "2i2s")


@dataclass(frozen=True)
class Filtres:
    etablissement: str | None = None
    formation: str | None = None
    semestre: int | None = None  # écarte les AUTRES semestres ; un passage sans semestre reste permis


@dataclass(frozen=True)
class Candidat:
    """Un passage (child) avec sa provenance. `texte` sert à chercher et à noter, `contenu` au LLM."""

    cle: str
    texte: str
    contenu: str
    document_id: str
    empreinte: str = ""
    titre: str | None = None
    etablissement: str | None = None
    formation: str | None = None
    source_url: str | None = None
    page_start: int | None = None
    page_end: int | None = None
    parent_id: str | None = None
    parent_texte: str | None = None
    cosinus: float = 0.0
    score_rerank: float | None = None


class SourcePassages(ABC):
    """Les filtres et les droits (statut publié / validé) sont appliqués par la source."""

    @abstractmethod
    def dense(self, question: str, k: int, filtres: Filtres) -> list[str]: ...

    @abstractmethod
    def lexical(self, question: str, k: int, filtres: Filtres) -> list[str]: ...

    @abstractmethod
    def charger(self, question: str, cles: list[str]) -> list[Candidat]:
        """Candidats dans l'ordre demandé, cosinus calculé (même pour ceux trouvés par BM25)."""


@dataclass(frozen=True)
class Strategie:
    mode: str = "hybride"
    top_candidats: int = 10  # passages donnés au reranker
    top_final: int = 3  # passages donnés au LLM
    rerank: bool = True
    parent: bool = True
    parent_max_caracteres: int = 700  # /generate accepte 2 500 caractères en tout : 3 extraits + en-têtes

    def __post_init__(self):
        if self.mode not in MODES:
            raise ValueError(f"Mode inconnu : {self.mode!r} ({', '.join(MODES)}).")
        if not 1 <= self.top_final <= self.top_candidats:
            raise ValueError("Il faut 1 <= top_final <= top_candidats.")

    @property
    def nom(self) -> str:
        return self.mode + ("+rerank" if self.rerank else "")


@dataclass
class Resultats:
    passages: list[Candidat]
    candidats: list[Candidat]  # avant reranking
    latences_ms: dict[str, float] = field(default_factory=dict)
    rerank_applique: bool = False


def detecter_etablissement(question: str) -> str | None:
    """« frais de l'IIT ? » -> IIT. Rien si aucun établissement, ou plusieurs (comparaison)."""
    trouves = [e for e in ETABLISSEMENTS if re.search(rf"\b{e}\b", question, re.IGNORECASE)]
    return trouves[0] if len(trouves) == 1 else None


_ORDINAUX = {1: "premier|1er|first|1st", 2: "deuxieme|second|2eme|2nd", 3: "troisieme|third|3eme|3rd",
             4: "quatrieme|fourth|4eme|4th", 5: "cinquieme|fifth|5eme|5th", 6: "sixieme|sixth|6eme|6th"}


def detecter_semestre(question: str) -> int | None:
    """« matières du semestre 3 », « troisième semestre », « semester 3 » -> 3. Rien si plusieurs sont cités."""
    texte = "".join(c for c in unicodedata.normalize("NFKD", question.casefold()) if not unicodedata.combining(c))
    trouves = {int(n) for n in re.findall(r"\b(?:semestre|semester|s)\s?([1-6])\b", texte)}
    trouves |= {n for n, mots in _ORDINAUX.items() if re.search(rf"\b(?:{mots})\s+semest(?:re|er)\b", texte)}
    return trouves.pop() if len(trouves) == 1 else None


def extrait_parent(c: Candidat, limite: int) -> str:
    """Fenêtre du parent centrée sur le child : un parent entier (600 tokens) remplirait à lui
    seul le contexte du LLM. Coupe sur des mots entiers. Le child est toujours conservé en entier."""
    parent = (c.parent_texte or "").strip()
    child = c.contenu.strip()
    if not parent or len(child) >= limite:
        return child
    if len(parent) <= limite:
        return parent if child in parent else child
    debut = parent.find(child)
    if debut < 0:  # child remanié (contexte ajouté, tableau) : on ne devine pas sa place
        return child
    marge = (limite - len(child)) // 2
    a = max(0, min(debut - marge, len(parent) - limite))
    b = min(len(parent), a + limite)
    if a > 0:
        espace = parent.find(" ", a, debut)
        a = espace + 1 if espace >= 0 else debut
    fin_child = debut + len(child)
    if b < len(parent):
        espace = parent.rfind(" ", fin_child, b)
        b = espace if espace >= 0 else fin_child
    return ("… " if a > 0 else "") + parent[a:b].strip() + (" …" if b < len(parent) else "")


def _uniques(candidats: list[Candidat], cle) -> list[Candidat]:
    vus, gardes = set(), []
    for c in candidats:
        valeur = cle(c)
        if valeur and valeur in vus:
            continue
        vus.add(valeur)
        gardes.append(c)
    return gardes


def rechercher(question: str, source: SourcePassages, strategie: Strategie = Strategie(),
               reranker: Reranker | None = None, filtres: Filtres = Filtres()) -> Resultats:
    question = question.strip()
    if not question:
        return Resultats([], [])
    latences: dict[str, float] = {}
    depart = t = time.perf_counter()

    n = strategie.top_candidats
    large = n * 3  # marge pour la fusion et les doublons
    listes = []
    if strategie.mode in ("dense", "hybride"):
        listes.append(source.dense(question, large, filtres))
    if strategie.mode in ("lexical", "hybride"):
        listes.append(source.lexical(question, large, filtres))
    cles = listes[0] if len(listes) == 1 else [c for c, _ in fusion_rrf(listes, large)]
    candidats = _uniques(source.charger(question, cles), lambda c: c.empreinte)[:n]
    latences["recherche"] = (time.perf_counter() - t) * 1000

    classes, applique = candidats, False
    if strategie.rerank and reranker is not None and candidats:
        t = time.perf_counter()
        try:
            notes = reranker.noter(question, [c.texte for c in candidats])
            classes = [replace(c, score_rerank=s) for c, s in zip(candidats, notes, strict=True)]
            classes.sort(key=lambda c: -c.score_rerank)  # tri stable : à note égale, ordre d'origine
            applique = True
        except Exception:  # noqa: BLE001 - modèle absent, mémoire... : la recherche doit continuer
            logger.exception("Reranking impossible : ordre de la recherche conservé.")
        latences["rerank"] = (time.perf_counter() - t) * 1000

    if strategie.parent:
        # Deux childs du même parent donneraient presque le même extrait au LLM : on garde le meilleur.
        classes = _uniques(classes, lambda c: c.parent_id)
    finals = classes[: strategie.top_final]
    if strategie.parent:
        finals = [replace(c, contenu=extrait_parent(c, strategie.parent_max_caracteres)) for c in finals]
    latences["total"] = (time.perf_counter() - depart) * 1000
    return Resultats(finals, candidats, latences, applique)
