"""SA-54 : transmettre les passages retrouvés au LLM.

Choisit les passages fiables, les ordonne, et les met en forme dans la limite de
contexte du service LLM (/generate : 2 500 caractères), en gardant leur provenance.
"""
from app.services.rag.contract import Passage

LIMITE_CONTEXTE = 2500  # max_length du champ context de /generate (service LLM RC7)
SCORE_MINIMUM = 0.25  # en dessous : passage jugé non pertinent (à calibrer avec OB, SA-57/SA-58)
RATIO_MEILLEUR = 0.7  # on écarte aussi les passages nettement moins pertinents que le meilleur (< 70 %)
MAX_PASSAGES = 4


def _entete(numero: int, p: Passage) -> str:
    morceaux = [f"[Source {numero}]"]
    if p.establishment_code:
        morceaux.append(p.establishment_code)
    if p.title:
        morceaux.append(p.title)
    if p.page_start is not None:
        pages = f"p. {p.page_start}" if p.page_end in (None, p.page_start) else f"p. {p.page_start}-{p.page_end}"
        morceaux.append(pages)
    return " — ".join(morceaux)


def selectionner_passages(
    passages: list[Passage], score_minimum: float = SCORE_MINIMUM, deja_classes: bool = False
) -> list[Passage]:
    """Garde les passages assez pertinents, sans doublon, du meilleur au moins bon.

    `deja_classes` : le moteur a déjà reclassé et choisi ses passages (reranking, Top-10 -> Top-3).
    On garde alors son ordre et on n'applique que le seuil absolu : retrier par cosinus, ou écarter
    un passage loin du meilleur cosinus, annulerait le travail du reranker.

    Un passage est gardé si son score atteint le seuil absolu ET la moitié du meilleur score :
    on évite de citer une source qui partage seulement un mot avec la question.
    """
    if not passages:
        return []
    if deja_classes:
        tries, seuil = passages, score_minimum
    else:
        tries = sorted(passages, key=lambda x: x.score, reverse=True)
        seuil = max(score_minimum, tries[0].score * RATIO_MEILLEUR)
    vus: set[str] = set()
    choisis: list[Passage] = []
    for p in tries:
        if p.score < seuil or p.chunk_id in vus or not p.content.strip():
            continue
        vus.add(p.chunk_id)
        choisis.append(p)
        if len(choisis) == MAX_PASSAGES:
            break
    return choisis


def construire_contexte(passages: list[Passage], limite: int = LIMITE_CONTEXTE) -> tuple[str, list[Passage]]:
    """Met les passages en forme dans la limite de caractères.

    Renvoie (contexte, passages_utilisés). Un passage qui ne tient pas entièrement est coupé
    proprement (« … ») s'il reste assez de place, sinon il est ignoré : seuls les passages
    réellement transmis au LLM sont cités comme sources.
    """
    blocs: list[str] = []
    utilises: list[Passage] = []
    taille = 0
    for p in passages:
        entete = _entete(len(utilises) + 1, p)
        bloc = f"{entete}\n{p.content.strip()}"
        separateur = 2 if blocs else 0
        place = limite - taille - separateur
        if len(bloc) > place:
            if place - len(entete) < 120:  # trop peu de place pour un extrait utile
                break
            bloc = bloc[: place - 1].rstrip() + "…"
        blocs.append(bloc)
        utilises.append(p)
        taille += separateur + len(bloc)
    return "\n\n".join(blocs), utilises
