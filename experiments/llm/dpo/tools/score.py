"""Transparent metrics: automatic EM/latency and human-annotated generation metrics."""
import argparse,csv,json,pathlib,statistics,collections

def summarize(rows,human):
 ok=[r for r in rows if r.get('status')=='ok'];gen=[r for r in ok if r['task'].startswith('generate')];annot=[]
 for r in gen:
  h=human.get(r['id'],{})
  try:
   a,b,c,d,e,f=[int(h[k]) for k in ('hallucinated','claims_total','claims_supported','relevance_0_2','language_ok','concise_ok')]
   if not(a in (0,1) and 0<=c<=b and d in (0,1,2) and e in (0,1) and f in (0,1)):raise ValueError()
   annot.append((a,b,c,d,e,f))
  except (KeyError,ValueError,TypeError):continue
 ratio=lambda a,b:round(a/b,4) if b else None
 full=len(annot)==len(gen) and bool(gen)
 out={'attempted':len(rows),'successful':len(ok),'generation_successful':len(gen),'human_annotated':len(annot),'exact_match_all_attempted':ratio(sum(r.get('exact_match',False) for r in ok),len(rows)),'mean_http_latency_success_s':round(statistics.mean(r['latency_seconds'] for r in ok),4) if ok else None,'hallucination_rate':ratio(sum(x[0] for x in annot),len(annot)) if full else None,'faithfulness_claim_micro':ratio(sum(x[2] for x in annot),sum(x[1] for x in annot)) if full else None,'relevance_0_to_1':ratio(sum(x[3] for x in annot),2*len(annot)) if full else None,'language_compliance':ratio(sum(x[4] for x in annot),len(annot)) if full else None,'concision':ratio(sum(x[5] for x in annot),len(annot)) if full else None,'human_metrics_status':'complete' if full else 'pending_or_not_applicable'}
 for k in ['intent','budget_dt','online','language','bac_required','cin_copy_required','duration_years','fee_dt']:
  subset=[r for r in rows if isinstance(r.get('expected'),dict) and k in r['expected']]
  if subset:out[k+'_accuracy']=ratio(sum(bool((r.get('field_match') or {}).get(k)) and r.get('status')=='ok' for r in subset),len(subset))
 return out
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('run_dir',type=pathlib.Path);a=p.parse_args();d=a.run_dir;rows=[json.loads(l) for l in (d/'outputs.jsonl').read_text(encoding='utf8').splitlines() if l.strip()];h={r['id']:r for r in csv.DictReader((d/'human_review.csv').open(encoding='utf-8-sig'))};report={'overall':summarize(rows,h),'by_language':{l:summarize([r for r in rows if r['language']==l],h) for l in ('fr','en','arabizi')},'by_task':{t:summarize([r for r in rows if r['task']==t],h) for t in sorted({r['task'] for r in rows})},'warning':'Exact match is strict and not semantic equivalence. Human metrics are for free generation only; not a raw model vs full service comparison.'};(d/'metrics.json').write_text(json.dumps(report,indent=2),encoding='utf8');print(json.dumps(report,indent=2))
