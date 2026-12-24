"""Tests de la recherche avancée (hybride, reranking, parent-child, corpus V4, métriques), sans modèle ni base."""
import json
import math
import sys
import types

import numpy as np
import pytest

from app.services.rag.avance import corpus_v4 as v4
from app.services.rag.avance import metriques as m
from app.services.rag.avance.hybride import BM25, fusion_rrf, mots
from app.services.rag.avance.pipeline import (
    Candidat, Filtres, Strategie, detecter_etablissement, extrait_parent, rechercher,
)
from app.services.rag.avance.reranker import CrossEncoderReranker, Reranker
from app.services.rag.avance.retriever import RetrieverAvance
from app.services.rag.context import construire_contexte, selectionner_passages
from app.services.rag.contract import Passage
from app.services.rag.vector_retriever import RechercheIndisponible
from app.services.vector.embeddings import HashingEmbedder


# ---------- BM25 et RRF ----------
def test_mots_accents_pluriels_et_chiffres():
    assert mots("Les Débouchés du Master : 5200 DT") == ["debouche", "master", "5200", "dt"]
    assert mots("القانون الدستوري") == ["القانون", "الدستوري"]


def test_bm25_mot_exact_filtre_et_mot_absent():
    b = BM25({"a": "certification HCIA Huawei", "b": "certification Cisco CCNA", "c": "frais de scolarité"})
    assert [c for c, _ in b.rechercher("la certification HCIA ?", 5)] == ["a", "b"]
    assert [c for c, _ in b.rechercher("certification", 5, {"b"})] == ["b"]
    assert b.rechercher("piscine", 5) == [] and BM25({}).rechercher("frais", 5) == []


def test_rrf_recompense_l_accord():
    fusion = fusion_rrf([["a", "b", "c"], ["b", "d"]], 10)
    assert fusion[0][0] == "b" and fusion[0][1] == pytest.approx(1 / 62 + 1 / 61)
    assert len(fusion_rrf([["a", "b"]], 1)) == 1


# ---------- Pipeline ----------
class FauxReranker(Reranker):
    name = "faux"

    def __init__(self, notes=None, erreur=None):
        self.notes, self.erreur, self.appels = notes or {}, erreur, []

    def noter(self, question, textes):
        self.appels.append(textes)
        if self.erreur:
            raise self.erreur
        return [self.notes.get(t, 0.0) for t in textes]


class FausseSource:
    def __init__(self, candidats, dense=(), lexical=()):
        self.c = {c.cle: c for c in candidats}
        self._dense, self._lexical, self.filtres = list(dense), list(lexical), []

    def _filtre(self, cles, f):
        self.filtres.append(f.etablissement)
        return [c for c in cles if not f.etablissement or self.c[c].etablissement == f.etablissement]

    def dense(self, q, k, f):
        return self._filtre(self._dense, f)[:k]

    def lexical(self, q, k, f):
        return self._filtre(self._lexical, f)[:k]

    def charger(self, q, cles):
        return [self.c[c] for c in cles]


def cand(cle, parent=None, empreinte="", etab=None, cosinus=0.5):
    return Candidat(cle, f"t-{cle}", f"contenu {cle}", "D", empreinte or cle, etablissement=etab, parent_id=parent,
                    parent_texte=f"avant contenu {cle} après" if parent else None, cosinus=cosinus)


def test_top10_vers_top3_ordre_du_reranker():
    source = FausseSource([cand(f"c{i:02}") for i in range(30)], dense=[f"c{i:02}" for i in range(30)])
    rr = FauxReranker({"t-c09": 0.9, "t-c04": 0.8, "t-c10": 1.0})
    r = rechercher("frais", source, Strategie(mode="dense"), rr)
    assert len(rr.appels[0]) == 10  # seulement les 10 premiers : c10 n'est jamais noté
    assert [p.cle for p in r.passages] == ["c09", "c04", "c00"] and r.rerank_applique
    assert [c.cle for c in r.candidats] == [f"c{i:02}" for i in range(10)]
    assert set(r.latences_ms) == {"recherche", "rerank", "total"}


def test_reranker_en_panne_garde_l_ordre():
    source = FausseSource([cand("a"), cand("b")], dense=["b", "a"])
    r = rechercher("frais", source, Strategie(mode="dense"), FauxReranker(erreur=RuntimeError("mémoire")))
    assert [p.cle for p in r.passages] == ["b", "a"] and not r.rerank_applique


def test_hybride_doublons_et_un_seul_child_par_parent():
    source = FausseSource([cand("a", "P1"), cand("b", "P1"), cand("c", "P2"), cand("d", "P3", empreinte="c")],
                          dense=["a", "b"], lexical=["c", "d", "a"])
    r = rechercher("frais", source, Strategie(rerank=False))
    assert [p.cle for p in r.passages] == ["a", "c"]  # b : même parent que a ; d : même texte que c
    assert r.passages[0].contenu == "avant contenu a après"
    assert rechercher("  ", source).passages == []


def test_strategie_invalide():
    with pytest.raises(ValueError, match="Mode"):
        Strategie(mode="magique")
    with pytest.raises(ValueError, match="top_final"):
        Strategie(top_candidats=2, top_final=3)


@pytest.mark.parametrize("position", [0, 40, 99])
def test_extrait_parent_garde_le_child_et_la_limite(position):
    phrases = [f"Phrase numéro {i:03} du parent." for i in range(100)]
    child = phrases[position]
    c = Candidat("a", child, child, "D", parent_texte=" ".join(phrases))
    e = extrait_parent(c, 400)
    assert child in e and 300 < len(e) <= 404
    assert e.startswith("… ") == (position > 0) and e.endswith(" …") == (position < 99)
    assert all(mot in " ".join(phrases).split() for mot in e.replace("…", "").split())  # aucun mot coupé


def test_extrait_parent_cas_limites():
    base = dict(cle="a", texte="x", document_id="D")
    assert extrait_parent(Candidat(contenu="seul", **base), 100) == "seul"
    assert extrait_parent(Candidat(contenu="absent", parent_texte="autre texte " * 50, **base), 100) == "absent"
    assert extrait_parent(Candidat(contenu="long " * 50, parent_texte="z" * 900, **base), 100) == ("long " * 50).strip()


def test_detection_etablissement():
    assert detecter_etablissement("frais de l'iit ?") == "IIT" and detecter_etablissement("master 2I2S") == "2i2s"
    assert detecter_etablissement("IIT ou ISB ?") is None and detecter_etablissement("visa et bisous") is None


# ---------- Retriever et contexte ----------
def retriever(source, **kw):
    import contextlib

    return RetrieverAvance("avance", lambda: contextlib.nullcontext(source), Strategie(mode="dense"), kw.pop("reranker", None), **kw)


def test_retriever_contrat_filtre_auto_et_repli():
    source = FausseSource([cand("a", etab="IIT"), cand("b", etab="ISB")], dense=["b", "a"])
    r = retriever(source, reranker=FauxReranker({"t-a": 0.7}))
    assert [p.chunk_id for p in r.search("frais IIT").results] == ["a"]
    assert r.search("frais ISB", establishment_code="IIT").results[0].chunk_id == "a"  # le filtre explicite gagne
    assert r.search("frais IIT").results[0].rerank_score == 0.7
    source.filtres.clear()
    assert len(r.search("frais ISA").results) == 2 and source.filtres == ["ISA", None]
    assert r.search("frais ISA", establishment_code="ISA").results == []  # filtre demandé : pas de repli
    assert len(r.search("frais", top_k=1).results) == 1

    source.dense = lambda *a: (_ for _ in ()).throw(OSError("disque"))
    with pytest.raises(RechercheIndisponible, match="disque"):
        r.search("frais")


def test_contexte_ne_retrie_pas_apres_reranking():
    ps = [Passage(chunk_id=c, document_id="D", content="x" * 700, score=s) for c, s in (("a", 0.4), ("b", 0.9), ("c", 0.1))]
    assert [p.chunk_id for p in selectionner_passages(ps, deja_classes=True)] == ["a", "b"]
    assert [p.chunk_id for p in selectionner_passages(ps)] == ["b"]  # comportement existant inchangé
    contexte, utilises = construire_contexte([p.model_copy(update={"score": 0.9}) for p in ps])
    assert len(utilises) == 3 and len(contexte) <= 2500 and "…" not in contexte  # 3 extraits de 700 tiennent


def test_cross_encoder_sigmoide_et_compatibilite(monkeypatch):
    class CE:
        def __init__(self, *a, **k): ...

        def predict(self, paires, activation_fct=None, show_progress_bar=None):  # ancienne signature
            return np.array([0.0, 8.0, -900.0][: len(paires)])

    monkeypatch.setitem(sys.modules, "sentence_transformers", types.SimpleNamespace(CrossEncoder=CE))
    monkeypatch.setitem(sys.modules, "torch", types.SimpleNamespace(nn=types.SimpleNamespace(Identity=lambda: None)))
    notes = CrossEncoderReranker("m").noter("q", ["a", "b", "c"])
    assert notes[0] == 0.5 and notes[1] > 0.99 and 0 <= notes[2] < 1e-9
    assert CrossEncoderReranker("m").noter("q", []) == []


# ---------- Métriques ----------
def test_metriques_calculees_a_la_main():
    ids, rel = ["x", "a", "y", "b"], {"a": 2, "b": 1, "c": 1}
    assert m.precision(ids, rel, 4) == 0.5 and m.rappel(ids, rel, 4) == pytest.approx(2 / 3)
    assert m.hit(ids, rel, 1) == 0 and m.hit(ids, rel, 2) == 1 and m.rang_reciproque(ids, rel) == 0.5
    dcg, ideal = 3 / math.log2(3) + 1 / math.log2(5), 3 + 1 / math.log2(3) + 1 / 2
    assert m.ndcg(ids, rel, 4) == pytest.approx(dcg / ideal)
    assert m.ndcg(["a", "b", "c"], rel, 3) == pytest.approx(1)


def test_evaluer_parents_exactitudes_et_pool(tmp_path):
    f = tmp_path / "q.jsonl"
    f.write_text('{"id":"1","question":"frais","pertinents":["P2"],"etablissement":"IIT"}\n'
                 '{"id":"2","question":"autre","etablissement":"ISB"}\n', encoding="utf-8")
    questions = m.charger_questions(f)
    source = FausseSource([cand("a", "P1", etab="IIT"), cand("b", "P1"), cand("c", "P2")], dense=["a", "b", "c"])

    def executer(q):
        return rechercher(q["question"], source, Strategie(mode="dense", top_final=10, rerank=False, parent=False))

    r = m.evaluer(questions, executer, ks=(1, 3), niveau="parent")
    assert r["n_questions"] == 2 and r["n_annotees"] == 1
    assert r["resume"]["mrr"] == 0.5  # a et b = un seul parent, P2 est donc au rang 2
    assert r["resume"]["institution_accuracy"] == 0.5 and "total_ms_p95" in r["resume"]
    pool = m.pool_a_annoter(questions[:1], [executer, executer])
    assert [x["chunk_id"] for x in pool] == ["a", "b", "c"] and "rang" not in pool[0]
    f.write_text('{"id":"1","question":"x"}\n{"id":"1","question":"y"}', encoding="utf-8")
    with pytest.raises(ValueError, match="Ligne 2"):
        m.charger_questions(f)


# ---------- Corpus V4 ----------
EMB = HashingEmbedder(dim=256)


def livraison(dossier, statuts=("verified", "verified", "à vérifier"), decaler=False, **remplace):
    textes = ["Frais de la licence Big Data : 5200 DT", "Débouchés : data scientist, analyste", "Admission sur dossier et entretien"]
    childs = [{"chunk_id": f"C{i}", "parent_id": f"P{i}", "text": t, "embedding_text": f"Licence Big Data | {t}",
               "formation_name": "Licence Big Data", "section_title": f"S{i}", "verification_status": s}
              for i, (t, s) in enumerate(zip(textes, statuts))]
    parents = [{"parent_id": f"P{i}", "text": f"Présentation. {t}. Contact.", "institution": "ISB" if i == 1 else "IIT",
                "source_url": f"https://exemple.tn/{i}"} for i, t in enumerate(textes)]
    vecteurs = EMB.embed_passages([c["embedding_text"] for c in childs])
    mapping = [{"vector_index": i, "chunk_id": f"C{(i + decaler) % 3}"} for i in range(3)]
    dossier.mkdir(exist_ok=True)
    np.save(dossier / "embeddings_v4.npy", remplace.get("vecteurs", vecteurs))
    for nom, lignes in (("child_chunks", childs), ("parent_chunks", remplace.get("parents", parents))):
        (dossier / f"{nom}.jsonl").write_text("\n".join(json.dumps(x) for x in lignes), encoding="utf-8")
    (dossier / "vector_mapping.json").write_text(json.dumps(remplace.get("mapping", mapping)), encoding="utf-8")
    return dossier


def test_v4_index_seulement_les_passages_valides(tmp_path):
    corpus = v4.CorpusV4.lire(livraison(tmp_path / "in"))
    assert corpus.verifier_alignement(EMB) > 0.999 and corpus.statuts == {"verified": 2, "à vérifier": 1}
    manifest = v4.construire_index(corpus, tmp_path / "out", EMB.name)
    assert (manifest["childs_livres"], manifest["childs_indexes"]) == (3, 2)
    source = v4.SourceV4(tmp_path / "out", EMB)
    r = rechercher("admission entretien frais licence", source, Strategie(rerank=False))
    assert {p.cle for p in r.passages} == {"C0", "C1"}
    p = next(p for p in r.passages if p.cle == "C0")
    assert p.contenu.startswith("Présentation.") and p.source_url == "https://exemple.tn/0" and p.etablissement == "IIT"
    assert [p.cle for p in rechercher("licence", source, Strategie(rerank=False), filtres=Filtres("isb")).passages] == ["C1"]
    assert len(rechercher("licence", source, Strategie(rerank=False), filtres=Filtres(formation="licence-big-data")).passages) == 2
    assert rechercher("licence", source, Strategie(rerank=False), filtres=Filtres(formation="droit")).passages == []


def test_v4_experimental_refuse_par_l_api(tmp_path):
    corpus = v4.CorpusV4.lire(livraison(tmp_path / "in", statuts=("review",) * 3))
    with pytest.raises(v4.CorpusInvalide, match="Aucun passage validé"):
        v4.construire_index(corpus, tmp_path / "out", EMB.name)
    v4.construire_index(corpus, tmp_path / "exp", EMB.name, experimental=True)
    with pytest.raises(v4.CorpusInvalide, match="interdit"):
        v4.SourceV4(tmp_path / "exp", EMB)
    assert len(v4.SourceV4(tmp_path / "exp", EMB, experimental=True).passages) == 3
    with pytest.raises(v4.CorpusInvalide, match="absent"):
        v4.SourceV4(tmp_path / "rien", EMB)


def test_v4_passages_modifies_apres_construction(tmp_path):
    v4.construire_index(v4.CorpusV4.lire(livraison(tmp_path / "in")), tmp_path / "out", EMB.name)
    f = tmp_path / "out" / "passages.jsonl"
    f.write_text(f.read_text(encoding="utf-8").replace("5200", "9999"), encoding="utf-8")
    with pytest.raises(v4.CorpusInvalide, match="modifié"):
        v4.SourceV4(tmp_path / "out", EMB)


@pytest.mark.parametrize("remplace, message", [
    ({"vecteurs": np.ones((3, 256), "float32")}, "non normalisés"),
    ({"vecteurs": np.eye(2, 256, dtype="float32")}, "pour 3 childs"),
    ({"parents": [{"parent_id": "P0", "text": "x"}]}, "introuvable"),
    ({"mapping": [{"vector_index": 0, "chunk_id": "C0"}]}, "sans trou"),
    ({"mapping": ["C0", "C1", "C9"]}, "différents"),
])
def test_v4_fichiers_incoherents(tmp_path, remplace, message):
    with pytest.raises(v4.CorpusInvalide, match=message):
        v4.CorpusV4.lire(livraison(tmp_path / "in", **remplace))


def test_v4_mapping_decale_et_fichier_manquant(tmp_path):
    corpus = v4.CorpusV4.lire(livraison(tmp_path / "in", decaler=True))  # tailles bonnes, contenu faux
    with pytest.raises(v4.CorpusInvalide, match="ne correspondent pas"):
        corpus.verifier_alignement(EMB)
    (tmp_path / "in" / "vector_mapping.json").unlink()
    with pytest.raises(v4.CorpusInvalide, match="mapping"):
        v4.CorpusV4.lire(tmp_path / "in")


@pytest.mark.parametrize("nom, contenu", [
    ("m.json", '{"0": "a", "1": "b"}'), ("m.json", '{"b": 1, "a": 0}'), ("m.json", '["a", "b"]'),
    ("m.csv", "position,chunk_id\n1,b\n0,a\n"), ("m.jsonl", '{"row":1,"child_id":"b"}\n{"row":0,"child_id":"a"}'),
])
def test_v4_formats_de_mapping(tmp_path, nom, contenu):
    (tmp_path / nom).write_text(contenu, encoding="utf-8")
    assert v4.lire_mapping(tmp_path / nom, 2) == ["a", "b"]


@pytest.mark.parametrize("marque", [{"rag_eligible": False}, {"review_required": True}, {"verification_status": "TO_VERIFY"}])
def test_v4_marques_de_sa44_respectees(tmp_path, marque):
    d = livraison(tmp_path / "in")
    lignes = [json.loads(x) for x in (d / "child_chunks.jsonl").read_text(encoding="utf-8").splitlines()]
    lignes[0].update(marque)
    (d / "child_chunks.jsonl").write_text("\n".join(map(json.dumps, lignes)), encoding="utf-8")
    assert [p["chunk_id"] for p in v4.CorpusV4.lire(d).passages if v4.publiable(p)] == ["C1"]


def _reecrire(d, modifier):
    f = d / "child_chunks.jsonl"
    lignes = [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines()]
    modifier(lignes)
    f.write_text("\n".join(map(json.dumps, lignes)), encoding="utf-8")


def test_v4_titre_seul_ecarte(tmp_path):
    d = livraison(tmp_path / "in", statuts=("verified",) * 3)
    _reecrire(d, lambda x: (x[0].update(text="Semestre 1", section_title="Semestre 1"), x[1].update(text="القانون الدستوري")))
    corpus = v4.CorpusV4.lire(d)
    assert v4.construire_index(corpus, tmp_path / "a", EMB.name)["childs_indexes"] == 2
    assert v4.construire_index(corpus, tmp_path / "b", EMB.name, experimental=True)["titres_seuls"] == 1
    assert v4.construire_index(corpus, tmp_path / "c", EMB.name, experimental=True, garder_titres=True)["childs_indexes"] == 3


def test_v4_meme_texte_dans_deux_formations_garde_les_deux(tmp_path):
    d = livraison(tmp_path / "in", statuts=("verified",) * 3)

    def meme(x):
        for i, f in enumerate(("isb-finance", "isb-management", "isb-management")):
            x[i].update(text="Programme commun", formation_key=f, institution_key="isb")

    _reecrire(d, meme)
    v4.construire_index(v4.CorpusV4.lire(d), tmp_path / "out", EMB.name)
    r = rechercher("programme", v4.SourceV4(tmp_path / "out", EMB), Strategie(rerank=False))
    assert sorted(p.formation for p in r.passages) == ["isb-finance", "isb-management"]
    assert {p.etablissement for p in r.passages} == {"ISB"}


@pytest.mark.parametrize("manifest", [{"file_checksums": {"child_chunks.jsonl": "0"}}, {"corpus_sha256": "0"}, {"model": "autre/modele"}])
def test_v4_manifeste_verifie(tmp_path, manifest):
    d = livraison(tmp_path / "in")
    (d / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(v4.CorpusInvalide):
        v4.CorpusV4.lire(d)
