"""SA-65 : outils de consultation des formations (type READ).

Chaque outil a un modèle d'entrée (validé avant l'appel) et une fonction qui appelle
les API du catalogue de Marwen, puis renvoie (data, sources) dans un format compact
pour le LLM. Une donnée absente reste null : aucun tarif ni condition n'est inventé.
"""
import re
from collections.abc import Callable
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.services.agent.tools.catalog_api import CatalogApi
from app.services.agent.tools.contract import ToolKind, ToolSource

Niveau = Literal["preparatoire", "licence", "ingenieur", "master", "autre"]
Etablissement = Literal["IIT", "ISB", "ISA", "2i2s"]


def _annee(v: str | None) -> str | None:
    if v is None:
        return v
    if not re.fullmatch(r"\d{4}-\d{4}", v) or int(v[5:]) != int(v[:4]) + 1:
        raise ValueError("annee doit être au format AAAA-AAAA, ex. 2026-2027")
    return v


class Entree(BaseModel):
    model_config = ConfigDict(extra="forbid")  # un argument inconnu est refusé


class AvecAnnee(Entree):
    """Entrée avec une année universitaire optionnelle (AAAA-AAAA, années consécutives)."""

    annee: str | None = Field(None, description="Année universitaire AAAA-AAAA, ex. 2026-2027")

    @field_validator("annee")
    @classmethod
    def _valider_annee(cls, v: str | None) -> str | None:
        return _annee(v)


def _montant(v: Any) -> float | None:
    return None if v is None else float(v)


def _formation(f: dict) -> dict:
    etab = f.get("etablissement") or {}
    return {
        "id": f["id"],
        "code": f["code"],
        "intitule": f["intitule"],
        "niveau": f["niveau"],
        "domaine": f.get("domaine"),
        "duree_annees": f.get("duree_annees"),
        "langue_enseignement": f.get("langue_enseignement"),
        "etablissement": etab.get("code"),
        "etablissement_nom": etab.get("nom"),
    }


def _source(etab: dict | None, titre: str) -> ToolSource:
    etab = etab or {}
    return ToolSource(establishment_code=etab.get("code", "?"), title=titre, source_url=etab.get("site_web"))


def _sources_etablissements(formations: list[dict], titre: str) -> list[ToolSource]:
    vus: dict[str, ToolSource] = {}
    for f in formations:
        etab = f.get("etablissement") or {}
        if etab.get("code") and etab["code"] not in vus:
            vus[etab["code"]] = _source(etab, titre)
    return list(vus.values())


def _tarif(t: dict | None) -> dict | None:
    if t is None:
        return None
    return {
        "annee": t["annee_universitaire"],
        "frais_inscription": _montant(t.get("frais_inscription")),
        "frais_scolarite": _montant(t.get("frais_scolarite")),
        "total_annuel": _montant(t.get("total_annuel")),
        "devise": t.get("devise"),
        "modalites_paiement": t.get("modalites_paiement"),
        "remarques": t.get("remarques"),
    }


def _conditions(c: dict | None) -> dict | None:
    if c is None:
        return None
    return {
        "diplome_requis": c.get("diplome_requis"),
        "niveau_acces": c.get("niveau_acces"),
        "moyenne_minimale": _montant(c.get("moyenne_minimale")),
        "test_anglais_requis": c.get("test_anglais_requis"),
        "entretien_requis": c.get("entretien_requis"),
        "pieces_requises": c.get("pieces_requises") or [],
        "description": c.get("description"),
    }


# ---------- Entrées ----------
class SansArgument(Entree):
    pass


class RechercheFormations(Entree):
    etablissement: Etablissement | None = Field(None, description="Code établissement : IIT, ISB, ISA ou 2i2s")
    niveau: Niveau | None = None
    domaine: str | None = Field(None, max_length=150, description="Ex. informatique, gestion")
    texte: str | None = Field(None, min_length=2, max_length=100, description="Mots-clés libres")
    limit: int = Field(10, ge=1, le=20)


class UneFormation(Entree):
    formation_id: int = Field(ge=1)


class TarifsFormation(AvecAnnee):
    formation_id: int = Field(ge=1)


class RechercheParBudget(AvecAnnee):
    budget_max_dt: float = Field(ge=0, description="Total annuel maximum en dinars (inscription + scolarité)")
    etablissement: Etablissement | None = None
    niveau: Niveau | None = None
    limit: int = Field(10, ge=1, le=20)


class Comparaison(AvecAnnee):
    formation_ids: list[int] = Field(min_length=2, max_length=4, description="2 à 4 identifiants de formations")

    @field_validator("formation_ids")
    @classmethod
    def _distincts(cls, v: list[int]) -> list[int]:
        if len(set(v)) != len(v) or any(i < 1 for i in v):
            raise ValueError("formation_ids doit contenir 2 à 4 identifiants positifs distincts")
        return v


# ---------- Fonctions ----------
Resultat = tuple[Any, list[ToolSource]]


def list_etablissements(api: CatalogApi, _: SansArgument) -> Resultat:
    etabs = api.get("/etablissements")
    data = [{"code": e["code"], "nom": e["nom"], "ville": e.get("ville"), "site_web": e.get("site_web")} for e in etabs]
    return data, [_source(e, f"Établissement {e['code']}") for e in etabs]


def search_formations(api: CatalogApi, a: RechercheFormations) -> Resultat:
    page = api.get(
        "/formations",
        {"etablissement": a.etablissement, "niveau": a.niveau, "domaine": a.domaine, "q": a.texte, "limit": a.limit},
    )
    items = page["items"]
    return {"total": page["total"], "formations": [_formation(f) for f in items]}, _sources_etablissements(
        items, "Catalogue des formations"
    )


def get_formation(api: CatalogApi, a: UneFormation) -> Resultat:
    f = api.get(f"/formations/{a.formation_id}")
    data = {**_formation(f), "description": f.get("description"), "nombre_modules": len(f.get("modules") or [])}
    return data, [_source(f.get("etablissement"), f"Fiche formation : {f['intitule']}")]


def get_programme(api: CatalogApi, a: UneFormation) -> Resultat:
    f = api.get(f"/formations/{a.formation_id}")
    p = api.get(f"/formations/{a.formation_id}/programme")
    modules = [
        {
            "annee": m["annee"],
            "semestre": m["semestre"],
            "intitule": m["intitule"],
            "credits": _montant(m.get("credits")),
            "volume_horaire": m.get("volume_horaire"),
        }
        for m in p["modules"]
    ]
    data = {
        "formation_id": a.formation_id,
        "intitule": f["intitule"],
        "total_credits": _montant(p.get("total_credits")),
        "modules": modules,
    }
    return data, [_source(f.get("etablissement"), f"Programme : {f['intitule']}")]


def get_tarifs(api: CatalogApi, a: TarifsFormation) -> Resultat:
    f = api.get(f"/formations/{a.formation_id}")
    tarifs = api.get(f"/formations/{a.formation_id}/tarifs", {"annee": a.annee})
    data = {"formation_id": a.formation_id, "intitule": f["intitule"], "tarifs": [_tarif(t) for t in tarifs]}
    if not tarifs:
        data["message"] = "Aucun tarif officiel enregistré pour cette formation" + (f" en {a.annee}." if a.annee else ".")
    return data, [_source(f.get("etablissement"), f"Tarifs : {f['intitule']}")]


def get_conditions(api: CatalogApi, a: UneFormation) -> Resultat:
    f = api.get(f"/formations/{a.formation_id}")  # NOT_FOUND si la formation n'existe pas
    c = api.get(f"/formations/{a.formation_id}/conditions")  # NOT_FOUND si non renseignées
    return {"formation_id": a.formation_id, "intitule": f["intitule"], **_conditions(c)}, [
        _source(f.get("etablissement"), f"Conditions d'admission : {f['intitule']}")
    ]


def search_tarifs(api: CatalogApi, a: RechercheParBudget) -> Resultat:
    page = api.get(
        "/tarifs",
        {
            "budget_max": a.budget_max_dt,
            "etablissement": a.etablissement,
            "niveau": a.niveau,
            "annee": a.annee,
            "limit": a.limit,
        },
    )
    items = page["items"]
    data = {
        "total": page["total"],
        "budget_max_dt": a.budget_max_dt,
        "resultats": [{"formation": _formation(t["formation"]), "tarif": _tarif(t)} for t in items],
    }
    return data, _sources_etablissements([t["formation"] for t in items], "Tarifs du catalogue")


def compare_formations(api: CatalogApi, a: Comparaison) -> Resultat:
    c = api.get("/formations/compare", {"ids": ",".join(map(str, a.formation_ids)), "annee": a.annee})
    formations = c["formations"]
    data = {
        "annee": c["annee_universitaire"],
        "formations": [
            {
                "formation": _formation(x["formation"]),
                "tarif": _tarif(x.get("tarif")),
                "conditions": _conditions(x.get("conditions")),
            }
            for x in formations
        ],
    }
    return data, _sources_etablissements([x["formation"] for x in formations], "Comparaison des formations")


# ---------- Déclaration ----------
class Outil(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    name: str
    description: str
    kind: ToolKind = ToolKind.READ
    requires_auth: bool = False
    requires_confirmation: bool = False
    entree: type[Entree]
    fonction: Callable[[CatalogApi, Any], Resultat]
    # SA-63 : pour un outil ACTION, phrase de confirmation montrée au candidat (arguments validés)
    resume: Callable[[Any, str], str] | None = None


OUTILS_CONSULTATION: list[Outil] = [
    Outil(
        name="list_etablissements",
        description="Liste les établissements du NAU (IIT, ISB, ISA, 2i2s) avec leur site officiel.",
        entree=SansArgument,
        fonction=list_etablissements,
    ),
    Outil(
        name="search_formations",
        description="Cherche des formations par établissement, niveau, domaine ou mots-clés.",
        entree=RechercheFormations,
        fonction=search_formations,
    ),
    Outil(
        name="get_formation",
        description="Donne la fiche d'une formation : intitulé, niveau, durée, langue, description.",
        entree=UneFormation,
        fonction=get_formation,
    ),
    Outil(
        name="get_programme",
        description="Donne le programme d'une formation : modules par année et semestre, crédits, volume horaire.",
        entree=UneFormation,
        fonction=get_programme,
    ),
    Outil(
        name="get_tarifs",
        description="Donne les tarifs officiels d'une formation (inscription, scolarité, total annuel), par année.",
        entree=TarifsFormation,
        fonction=get_tarifs,
    ),
    Outil(
        name="get_conditions",
        description="Donne les conditions d'admission d'une formation : diplôme, moyenne, test d'anglais, entretien, pièces.",
        entree=UneFormation,
        fonction=get_conditions,
    ),
    Outil(
        name="search_tarifs",
        description="Cherche les formations dont le total annuel ne dépasse pas un budget en dinars.",
        entree=RechercheParBudget,
        fonction=search_tarifs,
    ),
    Outil(
        name="compare_formations",
        description="Compare 2 à 4 formations : niveau, durée, tarif et conditions d'admission.",
        entree=Comparaison,
        fonction=compare_formations,
    ),
]
