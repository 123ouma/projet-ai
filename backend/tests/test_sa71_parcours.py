import json
from unittest.mock import Mock

import numpy as np
import pytest
from app.services.equivalence.selection_parcours import GI
from app.services.equivalence.workflow import analyze_case
from app.services.equivalence.analysis_repository import save_analysis
from app.services.equivalence.target_programme import ProgrammeReviewRequired, load_target_programme
from app.services.equivalence.report import generate_report


def plan(blocked=False):
    rows = [("lot", "formation", GI, {})]
    for i, (track, group) in enumerate([
        ("Tronc commun", ""), ("GLID", ""), ("GLID", "OP 4 : IA"),
        ("SDIA", "OP 4 : ERP"), ("GLID", "OP 2 : IoT")
    ]):
        rows.append(("lot", "course", GI, dict(
            candidate_id=str(i), course_id=str(i), formation_key=GI,
            course_name=["Python", "SQL", "Vision", "ERP", "IoT"][i],
            semester="1", credits="3", parcours=track, optional=bool(group),
            module_group=group, references=[dict(page=1, rows=[i])])))
    if blocked:
        rows.append(("lot", "flag", GI, dict(formation_key=GI, scope="PROGRAMME",
                    status="PENDING_REVIEW", block_matching=True)))
    return rows


def database(blocked=False):
    conn = Mock(autocommit=False)
    conn.execute.return_value.fetchone.return_value = ("READY_FOR_MATCHING", GI)
    conn.execute.return_value.fetchall.return_value = plan(blocked)
    return conn


def test_selection():
    conn = database()
    base = load_target_programme(conn, GI, parcours="GLID")
    assert [t["name"] for t in base] == ["Python", "SQL"]
    targets = load_target_programme(conn, GI, parcours="GLID", option="OP4")
    assert [t["name"] for t in targets] == ["Python", "SQL", "Vision"]
    assert targets[-1]["references"][0]["page"] == 1
    assert targets[-1]["credits"] == 3


@pytest.mark.parametrize("track,option", [(None, None), ("GLID", "OP9"), ("XYZ", None)])
def test_invalid_selection(track, option):
    with pytest.raises(ProgrammeReviewRequired):
        load_target_programme(database(), GI, parcours=track, option=option)


def test_quarantine_before_encoder_and_save():
    conn, encoder = database(True), Mock()
    with pytest.raises(ProgrammeReviewRequired) as error:
        analyze_case(conn, 1, encoder, "test", parcours="GLID", option="OP4")
    assert error.value.reason == "PROGRAMME_QUARANTINED"
    encoder.encode.assert_not_called()
    with pytest.raises(ProgrammeReviewRequired):
        save_analysis(conn, 1, GI, "test", {}, [])
    assert all("INSERT" not in call.args[0] for call in conn.execute.call_args_list)


def test_synthetic_workflow_and_pdf(tmp_path):
    conn, encoder = database(), Mock()
    subjects = [dict(subject_id=i, subject_name="Python", candidate_confirmed=True)
                for i in range(4)]
    conn.execute.return_value.fetchall.side_effect = [
        plan(), [(s,) for s in subjects], plan(), [(s,) for s in subjects]]
    conn.execute.return_value.fetchone.side_effect = [
        ("READY_FOR_MATCHING", GI), ("READY_FOR_MATCHING", GI), (42,)]
    encoder.encode.side_effect = lambda names, **kw: np.ones((len(names), 1))
    result = analyze_case(conn, 1, encoder, "test", parcours="GLID", option="OP4", persist=True)
    assert result["total_comparisons"] == 12
    assert result["analysis_id"] == 42
    assert all(len(row["top_matches"]) == 3 for row in result["results"])
    calls = conn.execute.call_args_list
    write = next(c for c in calls if "INSERT INTO smartcampus_app.services.equivalence_analyses" in c.args[0])
    assert write.args[1][-1].obj["selection"]["option"] == "OP4"
    matches = [dict(match_id=i, analysis_id=42, target_subject=r["target_subject"],
                    source_url=None, **r["best_match"]) for i, r in enumerate(result["results"])]
    snapshot = dict(case=dict(case_id=1, target_formation_key=GI), subjects=subjects,
                    analyses=[dict(**result, embedding_model="test", report_data=result)], matches=matches)
    path = tmp_path / "case.json"
    path.write_text(json.dumps(snapshot), encoding="utf-8")
    pdf = generate_report(path, tmp_path / "test.pdf", result["algorithm_version"])
    import pymupdf
    with pymupdf.open(pdf) as doc:
        text = "".join(page.get_text() for page in doc)
    assert all(word in text for word in ["GLID", "OP4", "NON OFFICIEL", "Vision"])
    matches[0]["human_review_required"] = False
    path.write_text(json.dumps(snapshot), encoding="utf-8")
    with pytest.raises(ValueError, match="INVALID_REPORT_MATCH"):
        generate_report(path, pdf, result["algorithm_version"])
