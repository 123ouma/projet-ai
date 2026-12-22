from unittest.mock import patch

from app.services.equivalence.academic_rules import evaluate_match
from app.services.equivalence.service import analyze_multiple_formations


def test_missing_academic_data():
    source = {
        "subject_name": "Python",
        "domain": "python",
        "grade": 15,
        "grade_scale": 20
    }

    target = {
        "name": "Python",
        "domain": "python"
    }

    result = evaluate_match(source, target, 0.90)

    assert "credits" in result["missing_data"]["source"]
    assert "hours" in result["missing_data"]["target"]
    assert result["academic_evidence_complete"] is False
    assert result["official_equivalence"] is False
    assert result["human_review_required"] is True


def test_multiple_formations():
    source = [
        {
            "subject_id": 1,
            "subject_name": "Python",
            "candidate_confirmed": True
        }
    ]

    formations = [
        {
            "formation_key": "BIG_DATA",
            "name": "Big Data",
            "modules": [{"name": "Python"}]
        },
        {
            "formation_key": "IOT",
            "name": "IoT",
            "modules": [{"name": "Networks"}]
        }
    ]

    with patch(
        "app.services.equivalence.service.analyze_with_encoder"
    ) as mock:
        mock.return_value = {
            "status": "PENDING_REVIEW",
            "official_equivalence": False
        }

        results = analyze_multiple_formations(
            source, formations, object()
        )

        assert len(results) == 2
        assert mock.call_count == 2
        assert results[0]["formation"]["formation_key"] == "BIG_DATA"
        assert results[1]["formation"]["formation_key"] == "IOT"
        assert all(
            r["analyse"]["official_equivalence"] is False
            for r in results
        )
