import re
import unicodedata

import numpy as np
from difflib import SequenceMatcher


ALGORITHM_VERSION = "SA71-V3-EXPERIMENTAL"


def normalize(text):
    text = unicodedata.normalize("NFKD", str(text))
    text = "".join(
        c for c in text
        if not unicodedata.combining(c)
    )
    return " ".join(
        re.findall(r"\w+", text.lower())
    )


def lexical_similarity(a, b):
    return SequenceMatcher(
        None, normalize(a), normalize(b)
    ).ratio()


def semantic_matrix(source_names, target_names, encoder):

    source_vectors = np.asarray(
        encoder.encode(
            source_names,
            normalize_embeddings=True
        )
    )

    target_vectors = np.asarray(
        encoder.encode(
            target_names,
            normalize_embeddings=True
        )
    )

    return target_vectors @ source_vectors.T


def rank_subjects(source, target, matrix, top_k=3):

    if not source or not target:
        raise ValueError("EMPTY_PROGRAMME")

    if not all(s.get("candidate_confirmed") for s in source):
        raise ValueError("UNCONFIRMED_SUBJECTS")

    if top_k < 1:
        raise ValueError("INVALID_TOP_K")

    matrix = np.asarray(matrix, dtype=float)

    if matrix.shape != (len(target), len(source)):
        raise ValueError("INVALID_MATRIX_SHAPE")

    if not np.isfinite(matrix).all():
        raise ValueError("INVALID_SIMILARITY_VALUES")

    results = []

    for i, target_subject in enumerate(target):

        candidates = []

        for j, source_subject in enumerate(source):

            source_name = source_subject["subject_name"]
            target_name = target_subject.get("matching_name", target_subject["name"])

            semantic = float(np.clip(matrix[i, j], 0, 1))

            lexical = lexical_similarity(
                source_name, target_name
            )

            score = 0.75 * semantic + 0.25 * lexical

            candidates.append({
                "source_subject_id": source_subject["subject_id"],
                "source_subject": source_name,
                "semantic_score": round(semantic, 4),
                "lexical_score": round(lexical, 4),
                "matching_score": round(score, 4),
                "human_review_required": True
            })

        candidates.sort(
            key=lambda x: x["matching_score"],
            reverse=True
        )

        results.append({
            "target_subject": target_subject["name"],
            "top_matches": candidates[:top_k],
            "official_equivalence": False
        })

    return {
        "algorithm_version": ALGORITHM_VERSION,
        "total_comparisons": matrix.size,
        "results": results,
        "official_equivalence": False
    }
