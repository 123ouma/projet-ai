"""Pipeline V5 : collecte ISB, fragments écartés, et exécution complète sans réseau ni modèle."""
import importlib.util, io, json, re, sys, types, zipfile, hashlib
from pathlib import Path

import pytest

pytest.importorskip('lxml')
V5 = Path(__file__).resolve().parents[1]/'experiments/SA-45/V5'


def charger(nom):
    spec = importlib.util.spec_from_file_location(nom, V5/f'{nom}.py'); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m); return m


def page(semestres, lien=True):
    tabs = ''.join(f'<a role="tab" id="t{s}" aria-controls="p{s}">Semestre {s}</a>' for s in semestres)
    return ('<html><body>'+tabs+''.join(f'<div role="tabpanel" id="p{s}" aria-labelledby="{f"t{s}" if lien else "x"}"><ul>'+''.join(f'<li> {c} </li>' for c in cs)+'</ul></div>' for s, cs in semestres.items())+'</body></html>').encode()


def test_collecte_lie_chaque_matiere_a_son_semestre():
    c = charger('collecte_isb')
    rows = c.matieres(page({1: ['Analyse', 'Analyse', ''], 2: ['Analyse', 'القانون']}), 'isb-finance', 'https://isb.tn/finance')
    assert [(r['semester'], r['course_name']) for r in rows] == [('1', 'Analyse'), ('2', 'Analyse'), ('2', 'القانون')]
    with pytest.raises(ValueError, match='sans panneau'): c.matieres(page({1: ['Analyse']}, lien=False), 'k', 'u')
    with pytest.raises(ValueError, match='aucune matière'): c.matieres(b'<html><body><p>x</p></body></html>', 'k', 'u')


def test_fragments_inutiles():
    r = charger('run_pipeline').reject_reason
    assert r(dict(text='Objectifs :\n', section_title='Objectifs :')) == 'TITLE_ONLY' and r(dict(text='M')) == 'FRAGMENT_TOO_SHORT'
    assert r(dict(text='Semestre 1\nAnalyse', section_title='Semestre 1')) is None


def test_pipeline_complet(tmp_path, monkeypatch):
    c, p = charger('collecte_isb'), charger('run_pipeline')
    faux = types.ModuleType('transformers')
    class Tok:
        @classmethod
        def from_pretrained(cls, _): return cls()
        def encode(self, t, add_special_tokens=True, verbose=False): return re.findall(r'\S+', t)+[0, 0]*add_special_tokens
    faux.AutoTokenizer = Tok; monkeypatch.setitem(sys.modules, 'transformers', faux); monkeypatch.setattr(p, 'ROOT', tmp_path)

    rapport = c.collecter(tmp_path/'blobs', tmp_path/'inputs', pause=0, lire=lambda url: page({s: [f'Cours {url[15:]} {s}.{i}' for i in range(3)] for s in (1, 2)}))
    assert rapport['rows'] == 13*6
    base = dict(institution_key='isb', formation_key='isb-finance', formation_name='Licence finance', sha256='0', source_url='u', token_count=3)
    def v4(pid, section, titre, *textes):
        return dict(base, parent_id=pid, section_type=section, section_title=titre, text=''.join(textes)), [
            dict(base, parent_id=pid, chunk_id=f'{pid}{i}', child_index=i, section_type=section, section_title=titre, text=t, embedding_text=t, rag_eligible=False) for i, t in enumerate(textes)]
    lots = [v4('A', 'OBJECTIFS', 'Objectifs', 'Objectifs\n', 'Former des analystes financiers'), v4('B', 'PROGRAMME', 'Semestre 6', 'tout mélangé'), v4('C', 'PROGRAMME', 'Programmes', 'Programmes')]
    contenus = {'parent_chunks.jsonl': [x for x, _ in lots], 'child_chunks.jsonl': [y for _, ys in lots for y in ys], 'table_units.jsonl': []}
    brut = {n: '\n'.join(map(json.dumps, v)).encode() for n, v in contenus.items()}
    with zipfile.ZipFile(tmp_path/'inputs/SmartCampus_Hybrid_V4_Corpus.zip', 'w') as z:
        for n, b in brut.items(): z.writestr(n, b)
        z.writestr('manifest.json', json.dumps(dict(file_checksums={n: hashlib.sha256(b).hexdigest() for n, b in brut.items()})))
    p.build(tmp_path/'blobs', no_embeddings=True)

    out = next((tmp_path/'outputs').iterdir()); lire = lambda n: [json.loads(x) for x in (out/n).read_text(encoding='utf8').splitlines()]
    childs = lire('child_chunks.jsonl'); formations = {x['formation_key'] for x in childs}
    assert not formations & {'isb-droit', 'isb-ief', 'isb-transport', 'isb-business-economics'}  # quarantaine
    assert {x['semester_number'] for x in childs if x['formation_key'] == 'isb-comptabilite'} == {1, 2}
    assert [x['record']['text'] for x in lire('excluded_children.jsonl')] == ['Objectifs\n'] and 'tout mélangé' not in json.dumps(childs)
    assert json.loads((out/'manifest.json').read_text(encoding='utf8'))['child_chunks'] == len(childs)
    # une page modifiée après la collecte est refusée
    blob = next(f for f in (tmp_path/'blobs').rglob('*') if f.is_file()); blob.write_bytes(b'autre')
    with pytest.raises(AssertionError): p.verify_rows(tmp_path/'blobs')
