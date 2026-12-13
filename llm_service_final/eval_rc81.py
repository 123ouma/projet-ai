"""Frozen synthetic API benchmark; real local Ollama. No tuning or training."""
import argparse, hashlib, json, statistics, time, unicodedata
from pathlib import Path
from fastapi.testclient import TestClient
import api


def norm(s):
    return ' '.join(unicodedata.normalize('NFKC', s).casefold().replace('’', "'").split()).rstrip('.!? ')


def rate(n,d):
    return round(100*n/d, 2) if d else None


def aggregate(rows):
    nlu=[r for r in rows if r['path']=='/understand']
    gen=[r for r in rows if r['path']=='/generate']
    lat=[r['wall_seconds'] for r in rows if r['http_status']==200]
    return dict(n=len(rows), http_ok=sum(r['http_status']==200 for r in rows),
                intent_accuracy_pct=rate(sum(r.get('intent_match') is True for r in nlu),len(nlu)),
                nlu_fields_exact_match_pct=rate(sum(r.get('exact_match') is True for r in nlu),len(nlu)),
                budget_accuracy_pct=rate(sum(r.get('budget_match') is True for r in nlu),len(nlu)),
                online_accuracy_pct=rate(sum(r.get('online_match') is True for r in nlu),len(nlu)),
                generation_reference_exact_match_pct=rate(sum(r.get('exact_match') is True for r in gen),len(gen)),
                mean_wall_seconds=round(statistics.mean(lat),3) if lat else None,
                median_wall_seconds=round(statistics.median(lat),3) if lat else None)


def execute(client,cases):
    rows=[]
    for case in cases:
        row={**case, 'http_status':None,'actual':None,'exact_match':False}
        t=time.perf_counter()
        try:
            res=client.post(case['path'],json=case['input'])
            row['http_status']=res.status_code
            row['actual']=res.json()
        except Exception as e:
            row['error']=str(e)
        row['wall_seconds']=round(time.perf_counter()-t,4)
        gold=case['gold']; actual=row['actual']
        if row['http_status']==200 and isinstance(actual,dict):
            if case['path']=='/understand':
                def same(k): return k in actual and type(actual[k]) is type(gold[k]) and actual[k]==gold[k]
                row.update(intent_match=same('intent'),budget_match=same('budget_dt'),online_match=same('online'),exact_match=all(same(k) for k in gold))
            elif isinstance(actual.get('response'),str):
                row['exact_match']=norm(actual['response']) in {norm(x) for x in gold['references']}
        if case['path']=='/generate':
            row['review']={k:None for k in ('hallucinated','claims_total','claims_supported','relevance_0_2','language_ok','concise_ok','answer_correct','abstained','notes')}
        else:
            row['review']={'normalization_faithful':None,'notes':None}
        rows.append(row)
        print(f"{len(rows)}/{len(cases)} {case['id']} {case['language']} HTTP {row['http_status']} {row['wall_seconds']}s",flush=True)
    return rows


def main():
    parser=argparse.ArgumentParser(); parser.add_argument('--output',required=True); args=parser.parse_args()
    out=Path(args.output)
    if out.exists(): raise FileExistsError(out)
    src=Path(__file__).with_name('rc81_eval_cases.json'); data=src.read_bytes(); cases=json.loads(data)
    assert len(cases)==36 and len({c['id'] for c in cases})==36
    with TestClient(api.app) as client:
        health=client.get('/health'); health.raise_for_status(); h=health.json()
        if not h.get('model_available'): raise RuntimeError('Ollama model missing')
        if h.get('pipeline_version')!='qlora-v4-rc8.1': raise RuntimeError('Expected RC8.1: '+str(h))
        # Warmup outside evaluation; exclude from timing/statistics.
        for route,payload in [('/generate',{'question':'Quel est le jour indiqué ?','context':'La réunion est jeudi.','language':'fr'}),('/understand',{'message':'Quel programme proposez-vous ?','language':'fr'})]:
            r=client.post(route,json=payload); r.raise_for_status()
        rows=execute(client,cases)
    summary={'overall':aggregate(rows),'by_language':{l:aggregate([r for r in rows if r['language']==l]) for l in ('fr','en','arabizi')},'by_endpoint':{p:aggregate([r for r in rows if r['path']==p]) for p in ('/understand','/generate')}}
    result={'protocol':'New synthetic frozen API cases after RC8.1; not independently human-authored; no RAG; warmup excluded; no adaptation on these cases','dataset_sha256':hashlib.sha256(data).hexdigest(),'health':h,'summary':summary,'results':rows}
    out.parent.mkdir(parents=True,exist_ok=True); out.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(summary,ensure_ascii=False,indent=2)); print(out)

if __name__=='__main__': main()
