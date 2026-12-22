import numpy as np
import pytest

from app.services.equivalence.matching import rank_subjects


SOURCE = [
    {
        "subject_id": 1,
        "subject_name": "Programmation Python",
        "candidate_confirmed": True
    },
    {
        "subject_id": 2,
        "subject_name": "Bases de donnees",
        "candidate_confirmed": True
    },
    {
        "subject_id": 3,
        "subject_name": "Communication",
        "candidate_confirmed": True
    }
]

TARGET = [
    {"name": "Python"},
    {"name": "Bases de donnees relationnelles"}
]

MATRIX = np.array([
    [0.92, 0.32, 0.15],
    [0.25, 0.95, 0.13]
])


def test_matching():

    result = rank_subjects(SOURCE, TARGET, MATRIX)

    assert result["total_comparisons"] == 6

    assert result["results"][0]["top_matches"][0][
        "source_subject_id"
    ] == 1

    assert result["results"][1]["top_matches"][0][
        "source_subject_id"
    ] == 2

    assert not result["official_equivalence"]


def test_top_k():

    result = rank_subjects(
        SOURCE, TARGET, MATRIX, top_k=2
    )

    assert all(
        len(row["top_matches"]) == 2
        for row in result["results"]
    )


def test_invalid_matrix():

    with pytest.raises(ValueError):
        rank_subjects(
            SOURCE, TARGET, np.zeros((2, 2))
        )


def test_unconfirmed_subject():

    source = [dict(
        SOURCE[0], candidate_confirmed=False
    )]

    with pytest.raises(ValueError):
        rank_subjects(
            source, TARGET, np.zeros((2, 1))
        )
