"""Index FAISS opérationnel du corpus V4 (SA-45, Islem) : contrôle, construction, recherche.

Rien n'est recalculé : ni extraction, ni chunking, ni embeddings. On lit les fichiers livrés, on
vérifie qu'ils vont ensemble, puis on construit l'index.

Dossier attendu, sous-dossiers compris (noms reconnus par motif) :
    *child*.jsonl      519 childs       *parent*.jsonl    263 parents
    *.npy              matrice (519, 384) normalisée L2
    *mapping*          ligne de la matrice -> chunk_id (.json, .jsonl ou .csv)
    manifest*.json     facultatif : sommes de contrôle et modèle, vérifiés s'ils sont là

Titres seuls : un child réduit à son titre (« Semestre 1 », « A propos ») n'apporte aucune réponse, mais
son texte d'embedding contient l'établissement, la formation et la section : il ressemble donc beaucoup
aux questions sans pouvoir y répondre. Il est écarté de l'index (environ un child V4 sur quatre).

Publication : seuls les passages au statut validé entrent dans l'index servi par l'API. Le mode
expérimental prend tout, pour l'évaluation, et l'API refuse de charger un tel index.
"""
import csv
import hashlib
import json
import os
import unicodedata
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from app.services.rag.avance.hybride import BM25
from app.services.rag.avance.pipeline import ETABLISSEMENTS, Candidat, Filtres, SourcePassages
from app.services.vector.faiss_store import FaissStore

MODELE_V4 = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
STATUTS_VALIDES = {"verified", "validated", "approved", "verifie", "valide", "approuve", "publie", "published"}
_CODES = {e.casefold(): e for e in ETABLISSEMENTS}  # « iit » -> « IIT », comme dans le catalogue
# Champ interne -> noms acceptés dans les fichiers livrés (seul endroit à adapter si un nom diffère).
CHAMPS = {
    "chunk_id": ("chunk_id", "child_id", "child_chunk_id", "id"),
    "parent_id": ("parent_id", "parent_chunk_id"),
    "texte": ("text", "chunk_text", "child_text", "parent_text", "content", "contenu"),
    "texte_embedding": ("embedding_text",),
    "etablissement": ("institution_key", "etablissement", "establishment_code", "establishment", "institution", "etablissement_code"),
    "formation": ("formation_name", "formation"),
    "formation_id": ("formation_key", "formation_id", "formation_code", "formation_slug"),
    "section": ("section_title", "section"),
    "section_type": ("section_type_v4", "section_type"),
    "source_url": ("source_url", "url", "source"),
    "document_id": ("document_key", "document_id", "source_id"),
    "page": ("page", "page_start", "pages"),
    "statut": ("verification_status", "statut_verification", "validation_status", "statut", "status"),
    "destination": ("destination_v4", "destination"),
}


class CorpusInvalide(ValueError):
    """Les fichiers livrés ne vont pas ensemble : on n'indexe pas."""


def _normal(valeur) -> str:
    # Accents retirés, mais les autres alphabets sont gardés (le corpus contient de l'arabe).
    texte = "".join(c for c in unicodedata.normalize("NFKD", str(valeur or "")) if not unicodedata.combining(c))
    return " ".join(texte.casefold().replace("_", " ").replace("-", " ").split())


def _lire(ligne: dict, champ: str):
    for nom in CHAMPS[champ]:
        if ligne.get(nom) not in (None, ""):
            return ligne[nom]
    return None


def _jsonl(chemin: Path) -> list[dict]:
    return [json.loads(x) for x in chemin.read_text(encoding="utf-8-sig").splitlines() if x.strip()]


def _un_fichier(dossier: Path, *motifs: str) -> Path | None:
    trouves = sorted({f for m in motifs for f in dossier.rglob(m) if f.is_file()})
    if len(trouves) > 1:
        raise CorpusInvalide(f"Plusieurs fichiers pour {motifs} : {[f.name for f in trouves]}. N'en garder qu'un.")
    return trouves[0] if trouves else None


def lire_mapping(chemin: Path, n: int) -> list[str]:
    """Liste des chunk_id dans l'ordre des lignes de la matrice."""
    if chemin.suffix == ".json":
        brut = json.loads(chemin.read_text(encoding="utf-8-sig"))
        if isinstance(brut, dict):
            if all(str(c).isdigit() for c in brut):  # {"0": "chunk-a"} ou {"0": {...}}
                brut = [{"position": int(c), **(v if isinstance(v, dict) else {"chunk_id": v})} for c, v in brut.items()]
            else:  # {"chunk-a": 0}
                brut = [{"position": v, "chunk_id": c} for c, v in brut.items()]
        elif brut and isinstance(brut[0], str):
            brut = [{"position": i, "chunk_id": c} for i, c in enumerate(brut)]
        lignes = brut
    elif chemin.suffix == ".jsonl":
        lignes = _jsonl(chemin)
    else:
        with chemin.open(encoding="utf-8-sig", newline="") as f:
            lignes = list(csv.DictReader(f))
    positions = {}
    for ligne in lignes:
        position = next((ligne[c] for c in ("vector_index", "vector_id", "embedding_index", "faiss_id", "position", "row", "index")
                         if ligne.get(c) not in (None, "")), None)
        chunk = _lire(ligne, "chunk_id")
        if position is None or chunk is None:
            raise CorpusInvalide(f"Mapping {chemin.name} : position du vecteur ou chunk_id absent ({sorted(ligne)}).")
        if int(position) in positions:
            raise CorpusInvalide(f"Mapping : la position {position} apparaît deux fois.")
        positions[int(position)] = str(chunk)
    if sorted(positions) != list(range(n)):
        raise CorpusInvalide(f"Mapping : {len(positions)} positions, attendu 0 à {n - 1} sans trou.")
    return [positions[i] for i in range(n)]


def _verifier_manifestes(dossier: Path, fichiers: tuple[Path, ...]) -> None:
    sommes = {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in fichiers}
    for m in sorted(dossier.rglob("manifest*.json")):
        manifest = json.loads(m.read_text(encoding="utf-8-sig"))
        attendus = dict(manifest.get("file_checksums") or {})
        if manifest.get("corpus_sha256"):  # manifest des embeddings : corpus à partir duquel ils ont été calculés
            attendus[fichiers[0].name] = manifest["corpus_sha256"]
        for nom, somme in sommes.items():
            if nom in attendus and attendus[nom] != somme:
                raise CorpusInvalide(f"{nom} ne correspond pas à {m.name} : fichier modifié ou versions mélangées.")
        if manifest.get("model") and manifest["model"].split("/")[-1] != MODELE_V4.split("/")[-1]:
            raise CorpusInvalide(f"Embeddings calculés avec {manifest['model']}, attendu {MODELE_V4}.")


@dataclass
class CorpusV4:
    passages: list[dict]  # même ordre que `vecteurs`
    vecteurs: np.ndarray
    fichiers: dict[str, str]  # nom -> sha256

    @property
    def statuts(self) -> dict[str, int]:
        return dict(Counter(str(p["statut"] or "ABSENT") for p in self.passages))

    @classmethod
    def lire(cls, dossier: Path | str) -> "CorpusV4":
        dossier = Path(dossier)
        f_child = _un_fichier(dossier, "*child*.jsonl")
        f_parent = _un_fichier(dossier, "*parent*.jsonl")
        f_npy = _un_fichier(dossier, "*.npy")
        f_map = _un_fichier(dossier, "*mapping*.json", "*mapping*.jsonl", "*mapping*.csv")
        manquants = [n for n, f in (("childs (*child*.jsonl)", f_child), ("parents (*parent*.jsonl)", f_parent),
                                    ("embeddings (*.npy)", f_npy), ("mapping (*mapping*)", f_map)) if f is None]
        if manquants:
            raise CorpusInvalide(f"Fichiers manquants dans {dossier} : {', '.join(manquants)}.")

        vecteurs = np.load(f_npy, allow_pickle=False).astype("float32")
        childs = {}
        for ligne in _jsonl(f_child):
            cle = _lire(ligne, "chunk_id")
            if cle is None:
                raise CorpusInvalide(f"Child sans identifiant (champs : {sorted(ligne)}).")
            if str(cle) in childs:
                raise CorpusInvalide(f"chunk_id en double : {cle}.")
            childs[str(cle)] = ligne
        parents = {str(_lire(p, "parent_id") or _lire(p, "chunk_id")): p for p in _jsonl(f_parent)}

        if vecteurs.ndim != 2 or len(vecteurs) != len(childs):
            raise CorpusInvalide(f"Matrice {vecteurs.shape} pour {len(childs)} childs.")
        normes = np.linalg.norm(vecteurs, axis=1)
        if not np.isfinite(vecteurs).all() or np.abs(normes - 1).max() > 1e-3:
            raise CorpusInvalide("Embeddings non normalisés (L2) ou valeurs non finies.")
        _verifier_manifestes(dossier, (f_child, f_parent))
        ordre = lire_mapping(f_map, len(vecteurs))
        if set(ordre) != set(childs):
            raise CorpusInvalide(f"Mapping et childs différents : {len(set(ordre) ^ set(childs))} identifiant(s) en écart.")

        passages = []
        for cle in ordre:
            c = childs[cle]
            parent_id = _lire(c, "parent_id")
            parent = parents.get(str(parent_id)) if parent_id is not None else None
            if parent is None:
                raise CorpusInvalide(f"Parent {parent_id!r} du child {cle} introuvable.")
            texte = _lire(c, "texte")
            if not texte:
                raise CorpusInvalide(f"Child {cle} sans texte.")

            def champ(nom, child=c, par=parent):  # une métadonnée absente du child est lue sur son parent
                valeur = _lire(child, nom)
                return valeur if valeur is not None else _lire(par, nom)

            passages.append({
                "chunk_id": cle, "parent_id": str(parent_id), "texte": str(texte),
                "texte_embedding": str(_lire(c, "texte_embedding") or texte), "parent_texte": str(_lire(parent, "texte") or ""),
                "statut": _lire(c, "statut"), "ocr_a_valider": bool(c.get("review_required") or parent.get("review_required")),
                # SA-44 marque ses preuves OCR « rag_eligible: false » tant qu'elles ne sont pas relues
                "rag_eligible": all(str(x.get("rag_eligible", True)).lower() not in ("false", "0") for x in (c, parent)),
                **{n: champ(n) for n in ("etablissement", "formation", "formation_id", "section", "section_type",
                                         "source_url", "document_id", "page", "destination")},
            })
        empreintes = {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in (f_child, f_parent, f_npy, f_map)}
        return cls(passages, vecteurs, empreintes)

    def verifier_alignement(self, embedder, n: int = 20, seuil: float = 0.99) -> float:
        """Réencode n childs : le vecteur livré doit être le même. Détecte un mapping décalé ou un
        autre modèle, ce qu'aucun contrôle de taille ne voit. Renvoie le cosinus minimum."""
        lignes = np.unique(np.linspace(0, len(self.passages) - 1, min(n, len(self.passages))).astype(int))
        nouveaux = embedder.embed_passages([self.passages[i]["texte_embedding"] for i in lignes])
        minimum = float((nouveaux * self.vecteurs[lignes]).sum(axis=1).min())
        if minimum < seuil:
            raise CorpusInvalide(f"Vecteurs et textes ne correspondent pas (cosinus minimum {minimum:.3f} < {seuil}).")
        return minimum


def titre_seul(p: dict) -> bool:
    texte = _normal(p["texte"])
    return texte == _normal(p["section"]) or len(texte) < 3


def publiable(p: dict) -> bool:
    return _normal(p["statut"]) in STATUTS_VALIDES and not p["ocr_a_valider"] and p["rag_eligible"] and not _exclu(p)


def _exclu(p: dict) -> bool:
    return titre_seul(p) or str(p["destination"] or "").upper().startswith("EXCLUDE")


def construire_index(corpus: CorpusV4, dossier: Path | str, modele: str = f"st:{MODELE_V4}", experimental: bool = False,
                     garder_titres: bool = False) -> dict:
    """`garder_titres` : seulement pour mesurer l'effet du filtre des titres seuls. Écrit index.faiss, passages.jsonl et manifest.json ; renvoie le manifest."""
    lignes = [i for i, p in enumerate(corpus.passages) if (
        publiable(p) if not experimental else not _exclu(p) or (garder_titres and titre_seul(p)))]
    if not lignes:
        raise CorpusInvalide(f"Aucun passage validé à publier (statuts : {corpus.statuts}). Utiliser le mode expérimental pour évaluer.")
    dossier = Path(dossier)
    dossier.mkdir(parents=True, exist_ok=True)
    manifeste = dossier / "manifest.json"
    manifeste.unlink(missing_ok=True)  # pas de manifest = index incomplet, refusé au chargement
    store = FaissStore(dossier, corpus.vecteurs.shape[1], modele)
    store.reconstruire([i + 1 for i in lignes], corpus.vecteurs[lignes])
    store.sauvegarder()
    contenu = "".join(json.dumps({"faiss_id": i + 1, **corpus.passages[i]}, ensure_ascii=False) + "\n" for i in lignes)
    (dossier / "passages.jsonl").write_text(contenu, encoding="utf-8")
    manifest = {
        "corpus": "V4", "experimental": experimental, "modele": modele, "dim": int(corpus.vecteurs.shape[1]),
        "childs_livres": len(corpus.passages), "childs_indexes": len(lignes),
        "titres_seuls": sum(map(titre_seul, corpus.passages)),
        "parents_indexes": len({corpus.passages[i]["parent_id"] for i in lignes}),
        "statuts": corpus.statuts, "sources_sha256": corpus.fichiers,
        "passages_sha256": hashlib.sha256(contenu.encode()).hexdigest(),
    }
    tmp = dossier / "manifest.json.part"
    tmp.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, manifeste)
    return manifest


class SourceV4(SourcePassages):
    def __init__(self, dossier: Path | str, embedder, experimental: bool = False):
        dossier = Path(dossier)
        try:
            self.manifest = json.loads((dossier / "manifest.json").read_text(encoding="utf-8"))
            contenu = (dossier / "passages.jsonl").read_text(encoding="utf-8")
        except FileNotFoundError as exc:
            raise CorpusInvalide(f"Index V4 absent de {dossier} : lancer « python -m app.scripts.index_v4 ».") from exc
        if self.manifest["experimental"] and not experimental:
            raise CorpusInvalide("Index V4 expérimental (passages non validés) : interdit dans l'API.")
        if hashlib.sha256(contenu.encode()).hexdigest() != self.manifest["passages_sha256"]:
            raise CorpusInvalide("passages.jsonl modifié depuis la construction de l'index : reconstruire.")
        self.embedder = embedder
        self.store = FaissStore(dossier, embedder.dim, embedder.name).charger()  # refuse un autre modèle
        self.passages = {p["chunk_id"]: p for p in map(json.loads, contenu.splitlines())}
        self._cle = {p["faiss_id"]: c for c, p in self.passages.items()}
        if self.store.taille != len(self.passages):
            raise CorpusInvalide(f"{self.store.taille} vecteurs pour {len(self.passages)} passages : reconstruire.")
        self._bm25 = BM25({c: p["texte_embedding"] for c, p in self.passages.items()})
        self._requete: tuple[str, np.ndarray] | None = None

    def _vecteur(self, question: str) -> np.ndarray:
        derniere = self._requete  # lu une fois : sans danger entre threads
        if derniere is None or derniere[0] != question:
            derniere = self._requete = (question, self.embedder.embed_query(question))
        return derniere[1]

    def _autorises(self, f: Filtres) -> list[str] | None:
        if not f.etablissement and not f.formation:
            return None
        etab, formation = _normal(f.etablissement), _normal(f.formation)
        return [
            c for c, p in self.passages.items()
            if (not etab or _normal(p["etablissement"]) == etab)
            and (not formation or formation in (_normal(p["formation_id"]), _normal(p["formation"])))
        ]

    def dense(self, question, k, filtres):
        cles = self._autorises(filtres)
        ids = None if cles is None else [self.passages[c]["faiss_id"] for c in cles]
        return [self._cle[i] for i, _ in self.store.rechercher(self._vecteur(question), k, ids)]

    def lexical(self, question, k, filtres):
        cles = self._autorises(filtres)
        return [c for c, _ in self._bm25.rechercher(question, k, None if cles is None else set(cles))]

    def charger(self, question, cles):
        if not cles:
            return []
        cosinus = self.store.cosinus(self._vecteur(question), [self.passages[c]["faiss_id"] for c in cles])
        resultat = []
        for c, cos in zip(cles, cosinus, strict=True):
            p = self.passages[c]
            titre = " — ".join(str(x) for x in (p["formation"], p["section"]) if x) or None
            pages = p["page"] if isinstance(p["page"], list) else [p["page"]]
            pages = [int(x) for x in pages if str(x or "").isdigit()]
            resultat.append(Candidat(
                cle=c, texte=p["texte_embedding"], contenu=p["texte"],
                document_id=str(p["document_id"] or p["formation_id"] or p["parent_id"]), # Le même programme sert à plusieurs formations : un doublon n'en est un que dans SA formation.
                empreinte=f"{_normal(p['formation_id'] or p['formation'])}|{_normal(p['texte'])}",
                titre=titre, etablissement=_CODES.get(_normal(p["etablissement"]), p["etablissement"]), formation=p["formation_id"] or p["formation"],
                source_url=p["source_url"], page_start=min(pages, default=None), page_end=max(pages, default=None),
                parent_id=p["parent_id"], parent_texte=p["parent_texte"], cosinus=cos,
            ))
        return resultat
