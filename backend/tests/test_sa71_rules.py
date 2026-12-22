from app.services.equivalence.academic_rules import evaluate_match


def test_potential_match():

    result = evaluate_match(
        {"subject_name": "Programmation Python"},
        {"name": "Python"},
        0.90
    )

    assert result["academic_decision"] == "POTENTIAL_MATCH"
    assert not result["official_equivalence"]
    assert result["human_review_required"]


def test_partial_match():

    result = evaluate_match(
        {"subject_name": "Algorithmique"},
        {"name": "Programmation"},
        0.75
    )

    assert result["academic_decision"] == "PARTIAL_MATCH"


def test_prerequisite():

    result = evaluate_match(
        {"subject_name": "Analyse mathematique"},
        {"name": "Machine Learning"},
        0.85
    )

    assert result["academic_decision"] == "PREREQUISITE_ONLY"


def test_unrelated_high_similarity():

    result = evaluate_match(
        {"subject_name": "Reseaux informatiques"},
        {"name": "Computer Vision"},
        0.95
    )

    assert result["academic_decision"] == "NO_JUSTIFIED_MATCH"


def test_insufficient_credits():

    result = evaluate_match(
        {"subject_name": "Python", "credits": 2},
        {"name": "Python", "credits": 5},
        0.95
    )

    assert result["academic_decision"] == "PARTIAL_MATCH"
    assert result["credits_sufficient"] is False


def test_missing_academic_evidence():

    result = evaluate_match(
        {"subject_name": "Python"},
        {"name": "Python"},
        0.95
    )

    assert result["credits_sufficient"] is None
    assert result["hours_sufficient"] is None
    assert result["syllabus_verified"] is False
    assert result["human_review_required"] is True
