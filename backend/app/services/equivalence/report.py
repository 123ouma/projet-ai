import json
from pathlib import Path
from collections import Counter
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Spacer,
    Table, TableStyle
)


def generate_report(snapshot_path, output_path, version="SA71-V2"):

    data = json.loads(
        Path(snapshot_path).read_text(encoding="utf-8")
    )

    case = data["case"]

    analysis = next(
        a for a in data["analyses"]
        if a["algorithm_version"] == version
    )

    if analysis["official_equivalence"]:
        raise ValueError("OFFICIAL_EQUIVALENCE_NOT_ALLOWED")

    matches = [
        m for m in data["matches"]
        if m["analysis_id"] == analysis["analysis_id"]
    ]

    subjects = {
        s["subject_id"]: s["subject_name"]
        for s in data["subjects"]
    }

    if not matches or len(matches) != analysis["target_subjects"] or len({m["target_subject"] for m in matches}) != len(matches):
        raise ValueError("INVALID_REPORT_TARGETS")
    if any(m["human_review_required"] is not True or m["source_subject_id"] not in subjects for m in matches):
        raise ValueError("INVALID_REPORT_MATCH")
    selection = (analysis.get("report_data") or {}).get("selection") or {}
    if selection.get("formation_key", case["target_formation_key"]) != case["target_formation_key"] or analysis.get("case_id", case["case_id"]) != case["case_id"]:
        raise ValueError("REPORT_CASE_MISMATCH")

    summary = Counter(
        m["academic_decision"] for m in matches
    )

    if dict(summary) != analysis["summary"]:
        raise ValueError("SUMMARY_MISMATCH")

    coverage = round(
        100 * (
            summary["POTENTIAL_MATCH"]
            + summary["PARTIAL_MATCH"]
        ) / len(matches),
        2
    )

    if coverage != float(analysis["indicative_coverage"]):
        raise ValueError("COVERAGE_MISMATCH")

    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    styles = getSampleStyleSheet()

    small = ParagraphStyle(
        "Cell",
        parent=styles["Normal"],
        fontSize=9,
        leading=12
    )

    def p(value, style=small):
        return Paragraph(escape(str(value)), style)

    doc = SimpleDocTemplate(
        str(output_path),
        pagesize=landscape(A4),
        rightMargin=35,
        leftMargin=35,
        topMargin=32,
        bottomMargin=32
    )

    elements = [
        Paragraph("SmartCampus AI", styles["Title"]),
        Paragraph(
            "Rapport indicatif d'équivalence académique",
            styles["Heading1"]
        ),
        p("DOCUMENT NON OFFICIEL - VALIDATION HUMAINE OBLIGATOIRE"),
        Spacer(1, 12)
    ]

    metadata = [
        ["Dossier", case["case_id"]],
        ["Formation cible", case["target_formation_key"]],
        ["Modèle", analysis["embedding_model"]],
        ["Version", analysis["algorithm_version"]],
        ["Matières sources", analysis["source_subjects"]],
        ["Matières cibles", analysis["target_subjects"]],
        ["Couverture indicative", f"{coverage:.2f}%"],
        ["Statut", analysis["status"]]
    ]

    if selection:
        metadata.extend([["Parcours", selection.get("parcours") or "Sans parcours"],
                         ["Option", selection.get("option") or "Aucune sélectionnée"],
                         ["Lot SQL", selection.get("batch_id")]])
    info = Table(
        [[p(a), p(b)] for a, b in metadata],
        colWidths=[160, 400],
        hAlign="LEFT"
    )

    info.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#EAF0F8")),
        ("GRID", (0, 0), (-1, -1), 0.3, colors.lightgrey),
        ("VALIGN", (0, 0), (-1, -1), "TOP")
    ]))

    elements.extend([
        info,
        Spacer(1, 14),
        Paragraph("Synthèse des décisions", styles["Heading2"])
    ])

    for decision, count in summary.items():
        elements.append(p(f"{decision} : {count}"))

    elements.extend([
        Spacer(1, 14),
        Paragraph(
            "Comparaison des matières",
            styles["Heading2"]
        )
    ])

    rows = [[
        p("Matière cible"),
        p("Matière source"),
        p("Score"),
        p("Décision académique"),
        p("Justification")
    ]]

    for match in sorted(matches, key=lambda m: m["match_id"]):

        rows.append([
            p(match["target_subject"]),
            p(subjects.get(
                match["source_subject_id"], "Non renseignée"
            )),
            p(match["matching_score"]),
            p(match["academic_decision"]),
            p(match["reason"])
        ])

    table = Table(
        rows,
        colWidths=[145, 155, 55, 125, 255],
        repeatRows=1
    )

    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#DBEAFE")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1),
         [colors.white, colors.HexColor("#F8FAFC")]),
        ("GRID", (0, 0), (-1, -1), 0.3, colors.lightgrey),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 7)
    ]))

    elements.append(table)

    elements.extend([
        Spacer(1, 12),
        Paragraph(
            "Donnees academiques manquantes",
            styles["Heading2"]
        )
    ])

    for match in matches:
        checks = {**match, **(match.get("academic_checks") or {})}
        missing = []

        if checks.get("credits_sufficient") is None:
            missing.append("Credits non verifies")

        if checks.get("hours_sufficient") is None:
            missing.append("Volume horaire non verifie")

        if checks.get("grade_percent") is None:
            missing.append("Note non exploitable")

        if checks.get("syllabus_verified") is not True:
            missing.append("Syllabus non verifie")

        if missing:
            elements.append(p(
                match["target_subject"] + " : "
                + "; ".join(missing)
            ))

    elements.append(p(
        "Les informations manquantes doivent etre "
        "completees ou verifiees par le responsable academique."
    ))

    elements.extend([
        Spacer(1, 12),
        Paragraph("Sources académiques", styles["Heading2"])
    ])

    for url in sorted({
        m["source_url"] for m in matches if m["source_url"]
    }):
        elements.append(p(url))

    elements.extend([
        Spacer(1, 12),
        Paragraph("Limites de l'analyse", styles["Heading2"]),
        p("La similarité des intitulés ne garantit pas une équivalence."),
        p("La couverture indicative ne représente pas les crédits accordés."),
        p("Les contenus détaillés et volumes horaires doivent être vérifiés."),
        p("La décision appartient au responsable académique.")
    ])

    doc.build(elements)

    return output_path


if __name__ == "__main__":

    path = generate_report(
        "data/equivalence/recovered/case_1.json",
        "data/equivalence/reports/case_1_equivalence_report.pdf"
    )

    print("SA-72 REPORT GENERATION: PASSED")
    print("PDF saved:", path)
    print("File size:", path.stat().st_size, "bytes")
