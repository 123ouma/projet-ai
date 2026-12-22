from collections import Counter
from .matching import rank_subjects, semantic_matrix
from .academic_rules import evaluate_match

PRIORITY = {
    "POTENTIAL_MATCH": 3,
    "PARTIAL_MATCH": 2,
    "PREREQUISITE_ONLY": 1,
    "NO_JUSTIFIED_MATCH": 0
}


def analyze_programme(source, target, matrix, top_k=3):

    ranked = rank_subjects(source, target, matrix, top_k)

    sources = {s["subject_id"]: s for s in source}
    targets = {t["name"]: t for t in target}

    if len(sources) != len(source):
        raise ValueError("DUPLICATE_SOURCE_IDS")

    if len(targets) != len(target):
        raise ValueError("DUPLICATE_TARGET_NAMES")

    results = []

    for row in ranked["results"]:

        target_subject = targets[row["target_subject"]]
        evaluated = []

        for candidate in row["top_matches"]:

            decision = evaluate_match(
                sources[candidate["source_subject_id"]],
                target_subject,
                candidate["matching_score"]
            )

            evaluated.append({**candidate, **decision})

        evaluated.sort(
            key=lambda x: (
                PRIORITY[x["academic_decision"]],
                x["matching_score"]
            ),
            reverse=True
        )

        results.append({
            "target_subject": row["target_subject"],
            "source_url": target_subject.get("source_url"),
            "best_match": evaluated[0],
            "top_matches": evaluated
        })

    summary = Counter(
        r["best_match"]["academic_decision"]
        for r in results
    )

    covered = summary["POTENTIAL_MATCH"] + summary["PARTIAL_MATCH"]

    reused = Counter(
        r["best_match"]["source_subject_id"]
        for r in results
        if r["best_match"]["academic_decision"]
        in {"POTENTIAL_MATCH", "PARTIAL_MATCH"}
    )

    return {
        "algorithm_version": ranked["algorithm_version"],
        "source_subjects": len(source),
        "target_subjects": len(target),
        "total_comparisons": ranked["total_comparisons"],
        "indicative_coverage": round(100 * covered / len(target), 2),
        "summary": dict(summary),
        "reused_source_subjects": {
            str(k): v for k, v in reused.items() if v > 1
        },
        "results": results,
        "official_equivalence": False,
        "status": "PENDING_REVIEW"
    }


def analyze_with_encoder(source, target, encoder, top_k=3):

    matrix = semantic_matrix(
        [s["subject_name"] for s in source],
        [t.get("matching_name", t["name"]) for t in target],
        encoder
    )

    return analyze_programme(source, target, matrix, top_k)


def analyze_multiple_formations(
    source, formations, encoder, top_k=3
):
    """Analyse un dossier pour plusieurs formations."""

    if not source:
        raise ValueError("Dossier candidat vide")

    if not formations:
        raise ValueError("Aucune formation selectionnee")

    analyses = []

    for formation in formations:
        modules = formation.get("modules", [])

        if not modules:
            raise ValueError(
                "Formation sans modules : "
                + formation["formation_key"]
            )

        analyse = analyze_with_encoder(
            source,
            modules,
            encoder,
            top_k=top_k
        )

        analyses.append({
            "formation": {
                "formation_key": formation["formation_key"],
                "name": formation["name"],
                "institution": formation.get("institution"),
                "modules": modules
            },
            "analyse": analyse
        })

    return analyses
