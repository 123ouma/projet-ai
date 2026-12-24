"""Métriques de recherche et comparaison de stratégies.

Jeu de questions (JSONL), une ligne par question :
    {"id": "Q01", "question": "...", "pertinents": {"chunk_id": 2, ...},
     "etablissement": "IIT", "formation": "..."}
`pertinents` : note 1 (utile) ou 2 (contient la réponse) ; une liste d'identifiants vaut note 1.
Les identifiants sont des childs, ou des parents avec niveau="parent".

Attention : Recall@K et NDCG@K dépendent des passages ANNOTÉS. Un passage pertinent jamais
annoté compte comme faux ; annoter l'union des Top-10 de toutes les stratégies (pooling).
"""
import json
import math
import statistics
from collections.abc import Callable
from pathlib import Path

from app.services.rag.avance.pipeline import Candidat, Resultats


def charger_questions(chemin: Path | str) -> list[dict]:
    questions, vus = [], set()
    for n, ligne in enumerate(Path(chemin).read_text(encoding="utf-8").splitlines(), start=1):
        if not ligne.strip():
            continue
        q = json.loads(ligne)
        if not q.get("id") or not q.get("question") or q["id"] in vus:
            raise ValueError(f"Ligne {n} : « id » unique et « question » obligatoires.")
        vus.add(q["id"])
        p = q.get("pertinents") or {}
        q["pertinents"] = {str(c): 1 for c in p} if isinstance(p, list) else {str(c): int(v) for c, v in p.items() if int(v) > 0}
        questions.append(q)
    return questions


def resoudre(questions: list[dict], passages: list[dict]) -> tuple[list[dict], list[str]]:
    """Adapte les annotations au corpus chargé. Renvoie (questions évaluables, id des questions écartées).

    Les identifiants absents du corpus sont retirés. Une règle désigne des parents par leur contenu, ce qui
    résiste à un nouveau chunking : {"formation": "isb-finance", "semestre": 3, "contient": "...", "note": 2}.
    Une règle sans résultat, ou une question sans plus aucune réponse (note 2), écarte la question.
    """
    connus = {p["parent_id"] for p in passages} | {p["chunk_id"] for p in passages}
    gardees, ecartees = [], []
    for q in questions:
        pertinents = {i: n for i, n in q["pertinents"].items() if i in connus}
        complet = True
        for r in q.get("regles", []):
            trouves = {
                p["parent_id"] for p in passages
                if p["formation_id"] == r["formation"]
                and ("semestre" not in r or p["semestre"] == r["semestre"])
                and ("section_type" not in r or p["section_type"] == r["section_type"])
                and ("contient" not in r or r["contient"].casefold() in p["parent_texte"].casefold())
                and " ".join(p["parent_texte"].split()).casefold() != " ".join(str(p["section"] or "").split()).casefold()
            }
            complet = complet and bool(trouves)
            pertinents.update(dict.fromkeys(trouves, int(r.get("note", 2))))
        if complet and (2 in pertinents.values() or not (q["pertinents"] or q.get("regles"))):
            gardees.append({**q, "pertinents": pertinents})
        else:
            ecartees.append(q["id"])
    return gardees, ecartees


def precision(ids: list[str], pertinents: dict[str, int], k: int) -> float:
    return sum(i in pertinents for i in ids[:k]) / k


def rappel(ids: list[str], pertinents: dict[str, int], k: int) -> float:
    return sum(i in pertinents for i in ids[:k]) / len(pertinents)


def hit(ids: list[str], pertinents: dict[str, int], k: int) -> float:
    return float(any(i in pertinents for i in ids[:k]))


def rang_reciproque(ids: list[str], pertinents: dict[str, int]) -> float:
    return next((1 / r for r, i in enumerate(ids, start=1) if i in pertinents), 0.0)


def ndcg(ids: list[str], pertinents: dict[str, int], k: int) -> float:
    def dcg(notes):
        return sum((2**g - 1) / math.log2(r + 1) for r, g in enumerate(notes, start=1))

    ideal = dcg(sorted(pertinents.values(), reverse=True)[:k])
    return dcg([pertinents.get(i, 0) for i in ids[:k]]) / ideal if ideal else 0.0


def _meme(a: str | None, b: str | None) -> float:
    return float((a or "").strip().casefold() == (b or "").strip().casefold())


def evaluer(questions: list[dict], executer: Callable[[dict], Resultats], ks: tuple[int, ...] = (1, 3, 5, 10),
            niveau: str = "child") -> dict:
    """`executer(question)` doit renvoyer au moins max(ks) passages classés (top_final = max(ks)).

    Les questions sans annotation comptent pour les latences et les exactitudes établissement /
    formation, mais pas pour les métriques de pertinence : voir n_annotees.
    """
    if niveau not in ("child", "parent"):
        raise ValueError("niveau = « child » ou « parent ».")

    def ids(passages: list[Candidat]) -> list[str]:
        bruts = [p.cle if niveau == "child" else (p.parent_id or p.cle) for p in passages]
        return list(dict.fromkeys(bruts))  # un parent trouvé deux fois ne compte qu'une fois

    mesures: dict[str, list[float]] = {}
    latences: dict[str, list[float]] = {}
    details = []

    def noter(nom, valeur):
        mesures.setdefault(nom, []).append(valeur)

    n_annotees = 0
    for q in questions:
        r = executer(q)
        for etape, ms in r.latences_ms.items():
            latences.setdefault(etape, []).append(ms)
        trouves, pertinents = ids(r.passages), q["pertinents"]
        if pertinents:
            n_annotees += 1
            for k in ks:
                noter(f"precision@{k}", precision(trouves, pertinents, k))
                noter(f"recall@{k}", rappel(trouves, pertinents, k))
                noter(f"hit@{k}", hit(trouves, pertinents, k))
                noter(f"ndcg@{k}", ndcg(trouves, pertinents, k))
            noter("mrr", rang_reciproque(trouves[: max(ks)], pertinents))
        premier = r.passages[0] if r.passages else None
        if q.get("etablissement"):
            noter("institution_accuracy", _meme(premier and premier.etablissement, q["etablissement"]))
        if q.get("formation"):
            noter("formation_accuracy", _meme(premier and premier.formation, q["formation"]))
        details.append({"id": q["id"], "trouves": trouves, "rang": next(
            (i for i, c in enumerate(trouves, start=1) if c in pertinents), None) if pertinents else None})

    resume = {nom: round(statistics.fmean(v), 4) for nom, v in mesures.items()}
    for etape, v in latences.items():
        tri = sorted(v)
        resume[f"{etape}_ms_median"] = round(statistics.median(tri), 2)
        resume[f"{etape}_ms_p95"] = round(tri[max(0, math.ceil(0.95 * len(tri)) - 1)], 2)
    return {"n_questions": len(questions), "n_annotees": n_annotees, "resume": resume, "details": details}


def pool_a_annoter(questions: list[dict], executions: list[Callable[[dict], Resultats]], profondeur: int = 10) -> list[dict]:
    """Union des candidats de toutes les stratégies, triée par identifiant : l'annotateur ne voit
    ni la stratégie ni le rang, pour ne favoriser aucune méthode."""
    lignes = []
    for q in questions:
        vus: dict[str, Candidat] = {}
        for executer in executions:
            for c in executer(q).passages[:profondeur]:
                vus.setdefault(c.cle, c)
        lignes += [
            {"id": q["id"], "question": q["question"], "chunk_id": c.cle, "parent_id": c.parent_id or "",
             "etablissement": c.etablissement or "", "formation": c.formation or "", "texte": c.texte, "note": ""}
            for c in sorted(vus.values(), key=lambda c: c.cle)
        ]
    return lignes
