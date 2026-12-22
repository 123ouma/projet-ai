from .matching import normalize


DOMAIN_PATTERNS = {
    "python": ["python"],
    "database": ["base de donnees", "bases de donnees", "database"],
    "algorithms": ["algorithmique", "algorithms"],
    "machine_learning": ["machine learning", "apprentissage automatique"],
    "deep_learning": ["deep learning"],
    "computer_vision": ["computer vision", "vision par ordinateur"],
    "data_engineering": ["data engineering"],
    "data_mining": ["data mining"],
    "mathematics": ["mathematique", "mathematiques", "algebre", "analyse mathematique"],
    "networks": ["reseaux", "networks"],
    "cloud": ["cloud", "virtualisation"],
    "operating_systems": ["systeme d exploitation", "systemes d exploitation"],
    "programming": ["programmation", "programming"],
    "communication": ["communication"],
    "business_intelligence": ["business intelligence"],
    "mlops": ["mlops"]
}

PREREQUISITES = {
    "machine_learning": {"mathematics", "python"},
    "deep_learning": {"mathematics", "python", "machine_learning"},
    "data_engineering": {"database", "python", "programming"},
    "data_mining": {"database", "mathematics"},
    "cloud": {"networks", "operating_systems"},
    "business_intelligence": {"database"},
    "mlops": {"operating_systems", "python", "cloud"}
}

RELATED = {
    frozenset(("algorithms", "programming")),
    frozenset(("python", "programming"))
}


def detect_domain(name):

    name = normalize(name)

    for domain, patterns in DOMAIN_PATTERNS.items():
        if any(pattern in name for pattern in patterns):
            return domain

    return None


def sufficient(source, target, field):

    a = source.get(field)
    b = target.get(field)

    if a is None or b is None:
        return None

    return float(a) >= float(b)


def evaluate_match(source, target, score):

    if not 0 <= score <= 1:
        raise ValueError("INVALID_SCORE")

    sd = source.get("domain") or detect_domain(
        source["subject_name"]
    )

    td = target.get("domain") or detect_domain(
        target["name"]
    )

    credits_ok = sufficient(source, target, "credits")
    hours_ok = sufficient(source, target, "hours")

    grade = source.get("grade")
    scale = source.get("grade_scale")

    grade_percent = (
        round(float(grade) / float(scale) * 100, 2)
        if grade is not None and scale is not None
        and float(scale) > 0
        else None
    )

    if not sd or not td:
        decision = "NO_JUSTIFIED_MATCH"
        reason = "Domaine academique non identifie"

    elif sd in PREREQUISITES.get(td, set()):
        decision = "PREREQUISITE_ONLY"
        reason = "Prerequis possible, equivalence non demontree"

    elif sd == td and score >= 0.80:

        if credits_ok is False or hours_ok is False:
            decision = "PARTIAL_MATCH"
            reason = "Volume academique insuffisant"
        else:
            decision = "POTENTIAL_MATCH"
            reason = "Domaine compatible et similarite forte"

    elif (
        sd == td
        or frozenset((sd, td)) in RELATED
    ) and score >= 0.65:

        decision = "PARTIAL_MATCH"
        reason = "Recouvrement academique partiel"

    else:
        decision = "NO_JUSTIFIED_MATCH"
        reason = "Equivalence insuffisamment justifiee"

    missing_data = {
        "source": [
            field for field in
            ("grade", "grade_scale", "credits", "hours", "description")
            if source.get(field) is None or source.get(field) == ""
        ],
        "target": [
            field for field in
            ("credits", "hours", "description")
            if target.get(field) is None or target.get(field) == ""
        ]
    }

    return {
        "missing_data": missing_data,
        "academic_evidence_complete": not any(missing_data.values()),
        "academic_decision": decision,
        "reason": reason,
        "source_domain": sd,
        "target_domain": td,
        "grade_percent": grade_percent,
        "credits_sufficient": credits_ok,
        "hours_sufficient": hours_ok,
        "syllabus_verified": False,
        "official_equivalence": False,
        "human_review_required": True
    }
