import numpy as np
from app.services.equivalence.service import analyze_programme


def test_academic_reranking():

    source = [
        {
            "subject_id": 1,
            "subject_name": "Python",
            "domain": "networks",
            "candidate_confirmed": True
        },
        {
            "subject_id": 2,
            "subject_name": "Python",
            "domain": "python",
            "candidate_confirmed": True
        }
    ]

    target = [{"name": "Python"}]

    matrix = np.array([[0.99, 0.85]])

    result = analyze_programme(
        source, target, matrix
    )

    best = result["results"][0]["best_match"]

    assert best["source_subject_id"] == 2
    assert best["academic_decision"] == "POTENTIAL_MATCH"
    assert result["status"] == "PENDING_REVIEW"
    assert not result["official_equivalence"]


def test_indicative_coverage():

    source = [{
        "subject_id": 1,
        "subject_name": "Python",
        "candidate_confirmed": True
    }]

    target = [
        {"name": "Python"},
        {"name": "Machine Learning"},
        {"name": "Communication"}
    ]

    matrix = np.array([
        [0.95],
        [0.75],
        [0.85]
    ])

    result = analyze_programme(
        source, target, matrix
    )

    assert result["indicative_coverage"] == 33.33
    assert result["summary"]["POTENTIAL_MATCH"] == 1
    assert result["summary"]["PREREQUISITE_ONLY"] == 1
    assert result["summary"]["NO_JUSTIFIED_MATCH"] == 1


def test_reused_source_warning():

    source = [{
        "subject_id": 1,
        "subject_name": "Python",
        "candidate_confirmed": True
    }]

    target = [
        {"name": "Python avance"},
        {"name": "Python"}
    ]

    result = analyze_programme(
        source, target, np.array([[0.95], [0.95]])
    )

    assert result["reused_source_subjects"] == {"1": 2}
    assert not result["official_equivalence"]
