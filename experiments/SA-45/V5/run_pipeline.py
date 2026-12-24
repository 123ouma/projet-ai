"""Build a private experimental V5 from V4 and independently verified HTML evidence."""
import argparse, csv, hashlib, json, re, subprocess, sys, zipfile
from collections import defaultdict
from pathlib import Path
from datetime import datetime
ROOT=Path(__file__).resolve().parent

def sha(data): return hashlib.sha256(data).hexdigest()
def norm(s): return ' '.join(str(s or '').split()).casefold()
def records(z,name): return [json.loads(l) for l in z.read(name).splitlines() if l.strip()]
def write(path, rows):
    path.write_text(''.join(json.dumps(r,ensure_ascii=False,allow_nan=False)+'\n' for r in rows),encoding='utf8')
def verify_rows(blobroot):
    from lxml import html
    groups=defaultdict(list); cache={}; seen=set()
    for file in sorted((ROOT/'inputs').glob('isb_*_audit.csv')):
        with file.open(encoding='utf-8-sig',newline='') as f:
            for r in csv.DictReader(f,delimiter=';'):
                h=r['source_sha256']; assert re.fullmatch('[a-f0-9]{64}',h)
                if h not in cache:
                    raw=(blobroot/h[:2]/h).read_bytes(); assert sha(raw)==h
                    cache[h]=html.fromstring(raw.decode('utf8'))
                doc=cache[h]; nodes=doc.xpath(r['xpath']); assert len(nodes)==1
                node=nodes[0]; assert norm(node.text_content())==norm(r['course_name'])
                panels=node.xpath('ancestor::*[@role="tabpanel"]'); assert panels and panels[-1].get('id')==r['panel_id']
                tabs=doc.xpath('//*[@role="tab" and @aria-controls=$p]',p=r['panel_id']); assert len(tabs)==1
                assert panels[-1].get('aria-labelledby')==tabs[0].get('id')
                assert norm(tabs[0].text_content())==f"semestre {r['semester']}"
                key=(r['formation_key'],r['semester'],norm(r['course_name'])); assert key not in seen; seen.add(key)
                groups[(r['formation_key'],int(r['semester']))].append(r)
    # collecte_isb.py écrit le nombre de lignes attendu ; sans lui, on garde celui de la première collecte (619).
    rapport=ROOT/'inputs/collecte.json'
    attendu=json.loads(rapport.read_text(encoding='utf8'))['rows'] if rapport.exists() else 619
    assert len(seen)==attendu, f'Unexpected CSV row count: {len(seen)} != {attendu}'
    return groups

def reject_reason(child):
    """Un fragment réduit au titre de sa section (« Objectifs ») ou à une lettre ne répond à aucune question."""
    text=norm(child['text'])
    if text==norm(child.get('section_title')): return 'TITLE_ONLY'
    if len(text)<3: return 'FRAGMENT_TOO_SHORT'
    return None

def build(blobroot, no_embeddings=False):
    from transformers import AutoTokenizer
    model_name='sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2'
    tok=AutoTokenizer.from_pretrained(model_name)
    def count(s): return len(tok.encode(s,add_special_tokens=True,verbose=False))
    def split(text,prefix,limit):
        parts=[]; cur=''
        for unit in re.split(r'(?<=[.!?])(?=\s)|(?<=\n)',text):
            for part in (re.findall(r'\S+\s*|\s+',unit) if count(prefix+unit.strip())>limit else [unit]):
                if count(prefix+(cur+part).strip())>limit:
                    if cur: parts.append(cur)
                    cur=part
                    if count(prefix+cur.strip())>limit: raise ValueError('Oversize unit')
                else: cur+=part
        if cur: parts.append(cur)
        assert ''.join(parts)==text
        return parts
    groups=verify_rows(blobroot)
    with zipfile.ZipFile(ROOT/'inputs/SmartCampus_Hybrid_V4_Corpus.zip') as z:
        manifest=json.loads(z.read('manifest.json'))
        for name,h in manifest['file_checksums'].items(): assert sha(z.read(name))==h
        oldp=records(z,'parent_chunks.jsonl'); oldc=records(z,'child_chunks.jsonl'); tables=records(z,'table_units.jsonl')
    affected={k for k,s in groups}; suspect={'isb-ief','isb-transport','isb-droit'}; programme_hold=suspect|{'isb-business-economics'}
    parents=[]; children=[]; excluded=[]; evidence=[]; kept=set(); byform=defaultdict(list)
    for p in oldp:
        k=p['formation_key']; byform[k].append(p); reason=None
        if k in suspect: reason='SOURCE_CONTENT_INCONSISTENT'
        elif k=='isb-licence-droit-affaires' and p['section_type']!='PROGRAMME': reason='NON_PROGRAMME_SOURCE_REVIEW'
        elif k in affected and p['section_type']=='PROGRAMME': reason='REPLACED_BY_PANEL_EVIDENCE' if k not in programme_hold else 'PROGRAMME_SOURCE_REVIEW'
        elif norm(p['text'])==norm(p.get('section_title')): reason='TITLE_ONLY'
        if reason: excluded.append(dict(reason=reason,record=p)); continue
        kept.add(p['parent_id']); parents.append(dict(p,corpus_version='hybrid-v5',rag_eligible=False,experimental_only=True))
    for c in oldc:
        if c['parent_id'] in kept: children.append(dict(c,corpus_version='hybrid-v5',rag_eligible=False,experimental_only=True))
    for (k,sem), rows in sorted(groups.items()):
        valid=[]
        for r in rows:
            reason='SOURCE_CONTENT_REVIEW' if k in programme_hold else ('PARAGRAPH_REVIEW' if r['status']!='TO_VERIFY' else None)
            evidence.append(dict(r,decision=reason or 'EXPERIMENTAL_CANDIDATE'))
            if not reason: valid.append(r)
        if not valid: continue
        hashes={r['source_sha256'] for r in valid}; assert len(hashes)==1
        h=next(iter(hashes)); template=next((p for p in byform[k] if p['sha256']==h),None)
        if template is None:
            # Source identity comes from verified CSV, not a fabricated SA-42 version.
            template=next(iter(byform[k]),{})
        name=template.get('formation_name',k); prefix=f'Établissement : ISB\nFormation candidate : {name}\nSection : PROGRAMME — Semestre {sem}\n\n'
        text=f'Semestre {sem}\n'+'\n'.join(r['course_name'] for r in valid)
        sid=sha(f'{k}|{sem}|{h}|v5|{text}'.encode())
        meta=dict(section_id=sid,institution_key='isb',formation_key=k,formation_name=name,source_url=valid[0]['source_url'],sha256=h,source_id=valid[0]['source_id'],section_type='PROGRAMME',section_title=f'Semestre {sem}',semester_number=sem,context=prefix,source_block_ids=[],source_evidence=valid,provenance_kind='VERIFIED_HTML_XPATH',verification_status='TO_VERIFY',experimental_only=True,rag_eligible=False,corpus_version='hybrid-v5',chunking_version='hybrid-v5',content_origin='HTML_PANEL_EVIDENCE')
        if template.get('sha256')==h:
            for field in ['version_id','document_key']:
                if field in template: meta[field]=template[field]
        for pi,pt in enumerate(split(text,'',600)):
            pid=sha(f'{sid}|parent|{pi}'.encode()); parents.append(dict(meta,parent_id=pid,parent_index=pi,text=pt,token_count=count(pt),chunk_level='parent'))
            fragments=split(pt,prefix,100)
            for ci,frag in enumerate(fragments):
                suffix=''
                if ci:
                    for word in reversed(fragments[ci-1].split()):
                        candidate=(word+' '+suffix).strip()
                        if len(tok.encode(candidate,add_special_tokens=False))>15 or count(prefix+candidate+' '+frag.strip())>100: break
                        suffix=candidate
                emb=prefix+(suffix+' '+frag.strip()).strip()
                children.append(dict(meta,parent_id=pid,parent_index=pi,child_index=ci,chunk_id=sha(f'{pid}|child|{ci}'.encode()),text=frag,embedding_text=emb,token_count=count(emb),actual_overlap=len(tok.encode(suffix,add_special_tokens=False)),chunk_level='child'))
    # Remove isolated child headings only if their entire parent was excluded;
    # preserve reconstructability of retained parents.
    assert len({p['parent_id'] for p in parents})==len(parents)
    assert len({c['chunk_id'] for c in children})==len(children)
    assert {p['parent_id'] for p in parents}=={c['parent_id'] for c in children}
    grouped=defaultdict(list)
    for c in children:
        assert c['text'].strip() and count(c['embedding_text'])<=100 and not c['rag_eligible']
        grouped[c['parent_id']].append(c)
    for p in parents:
        assert count(p['text'])<=600
        if p.get('content_origin')!='STRUCTURED_TABLE': assert ''.join(c['text'] for c in sorted(grouped[p['parent_id']],key=lambda c:c['child_index']))==p['text']
    # La reconstruction des parents est vérifiée ci-dessus : on peut maintenant écarter les fragments inutiles.
    excluded_children=[dict(reason=reject_reason(c),record=c) for c in children if reject_reason(c)]
    children=[c for c in children if not reject_reason(c)]
    assert {p['parent_id'] for p in parents}=={c['parent_id'] for c in children}, 'Parent sans fragment utile'
    table_ids={c.get('table_unit_id') for c in children if c.get('table_unit_id')}
    tables=[t for t in tables if t['table_unit_id'] in table_ids]; assert {t['table_unit_id'] for t in tables}==table_ids
    out=ROOT/'outputs'/datetime.now().strftime('v5_%Y%m%d_%H%M%S'); out.mkdir(parents=True,exist_ok=False)
    for name,data in [('parent_chunks.jsonl',parents),('child_chunks.jsonl',children),('table_units.jsonl',tables),('excluded_parents.jsonl',excluded),('excluded_children.jsonl',excluded_children),('isb_evidence.jsonl',evidence)]: write(out/name,data)
    m=dict(corpus_version='hybrid-v5',status='EXPERIMENTAL',parent_chunks=len(parents),child_chunks=len(children),formations_covered=len({c['formation_key'] for c in children}),excluded_parents=len(excluded),excluded_children=len(excluded_children),isb_verified_html_rows=len(evidence),academic_content_verified=False,privacy_review_completed=False,retrieval_quality_validated=False,legacy_pdf_corpus_reextracted=False,rag_publication=False,source_evidence_schema_requires_retrieval_adapter=True,file_checksums={p.name:sha(p.read_bytes()) for p in out.glob('*.jsonl')})
    (out/'manifest.json').write_text(json.dumps(m,indent=2),encoding='utf8')
    if not no_embeddings:
        import numpy as np
        from sentence_transformers import SentenceTransformer
        model=SentenceTransformer(model_name,device='cpu'); texts=[c['embedding_text'] for c in children]
        vectors=model.encode(texts,batch_size=32,normalize_embeddings=True,convert_to_numpy=True,show_progress_bar=True).astype('float32')
        assert vectors.shape==(len(children),384) and np.isfinite(vectors).all() and np.allclose(np.linalg.norm(vectors,axis=1),1,atol=1e-5)
        np.save(out/'minilm_embeddings.npy',vectors); write(out/'vector_mapping.jsonl',[dict(vector_id=i,chunk_id=c['chunk_id'],parent_id=c['parent_id']) for i,c in enumerate(children)])
        (out/'embeddings_manifest.json').write_text(json.dumps(dict(model=model_name,vectors=len(children),dimensions=384,normalized=True,corpus_sha256=sha((out/'child_chunks.jsonl').read_bytes()),rag_publication=False),indent=2),encoding='utf8')
    print(json.dumps(m,indent=2)); print('PRIVATE EXPERIMENTAL OUTPUT:',out)

if __name__=='__main__':
    ap=argparse.ArgumentParser(); ap.add_argument('--blobs',type=Path,default=Path.home()/'Downloads/SmartCampus_Data_Sprint1_PostgreSQL/SmartCampus_Data/data/document_store/blobs'); ap.add_argument('--tests-only',action='store_true'); ap.add_argument('--no-embeddings',action='store_true'); args=ap.parse_args()
    # Dans le dépôt, les tests SA-44 sont à la racine ; dans l'archive autonome, à côté de ce fichier.
    depot=ROOT.parents[2] if len(ROOT.parents)>2 else ROOT
    base=ROOT if (ROOT/'tests').is_dir() else depot
    subprocess.run([sys.executable,'-m','pytest','-q','tests'],cwd=base,check=True)
    if not args.tests_only: build(args.blobs,args.no_embeddings)
