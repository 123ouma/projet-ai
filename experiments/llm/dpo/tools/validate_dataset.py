"""Offline structural checks (not semantic or linguistic certification)."""
import json, hashlib, collections, pathlib, re, sys
R=pathlib.Path(__file__).resolve().parents[1]; D=R/'data'
def load(n): return [json.loads(l) for l in (D/n).read_text(encoding='utf-8').splitlines() if l.strip()]
def check():
 rows=load('preferences_all.jsonl');extra=load('arabizi_free_experimental.jsonl');seed=load('seed_original.jsonl'); m=json.loads((D/'manifest.json').read_text()); errors=[]
 def require(c,label):
  if not c:errors.append(label)
 require(len(seed)==34,'seed count');require(len(rows)==300,'main count');require(len(extra)==60,'experimental count')
 require(collections.Counter(r['language'] for r in rows)=={'fr':100,'en':100,'arabizi':100},'language balance')
 require(collections.Counter(r['split'] for r in rows)=={'train':210,'validation':30,'test':60},'split size')
 seen=set();groups=collections.defaultdict(set); prompts=set();allowed={'orientation','information','registration','confirm','reschedule','cancel','unclear'}
 for r in rows+extra:
  i=r['id'];require(i not in seen,f'{i} duplicate ID');seen.add(i);groups[r['group']].add(r['split']);p=r['prompt'];
  require(p[0]['role']=='system' and p[-1]['role']=='user',f'{i} roles');require(all(p[j]['role']==('user' if j%2 else 'assistant') for j in range(1,len(p))),f'{i} role alternation')
  k=json.dumps(p,sort_keys=True);require(k not in prompts,f'{i} duplicate prompt');prompts.add(k)
  require(r['chosen']!=r['rejected'],f'{i} identical preference')
  for key in ['chosen','rejected']:
   require(len(r[key])==1 and r[key][0]['role']=='assistant' and bool(r[key][0]['content'].strip()),f'{i} {key} structure')
   if r['task'].startswith('generate'):continue
   try:a=json.loads(r[key][0]['content'])
   except ValueError:errors.append(f'{i} invalid JSON');continue
   t=r['task']
   if t=='understand':
    require(set(a)=={'intent','budget_dt','online','normalized_message','language'},f'{i} NLU fields')
    require(a['intent'] in allowed and (a['budget_dt'] is None or type(a['budget_dt']) is int and a['budget_dt']>=0) and (a['online'] is None or type(a['online']) is bool) and a['language'] in {'fr','en','arabizi'} and (key=='rejected' or a['language']==r['language']) and bool(a['normalized_message'].strip()),f'{i} NLU values')
   elif t=='academic_classify':require(set(a)=={'intent'} and a['intent'] in {'admission','duree','tarif','other'},f'{i} intent schema')
   else:
    fields={'academic_admission':{'bac_required','cin_copy_required'},'academic_duree':{'duration_years'},'academic_tarif':{'fee_dt'}}[t];require(set(a)==fields,f'{i} extraction fields')
    require(all(v is None or (type(v) is bool if t=='academic_admission' else type(v) is int and v>=0) for v in a.values()),f'{i} extraction values')
   if key=='chosen':require(a==r['expected'],f'{i} expected mismatch')
  if r['task'].startswith('generate'):
   require(r['chosen'][0]['content']==r['expected'],f'{i} expected mismatch');require(len(r['context'])<=2500 and len(r['question'])<=600 and '[TEST]' in r['context'],f'{i} context bounds/test label')
 require(len(groups)==100 and all(len(v)==1 for v in groups.values()),'scenario split leakage')
 for s in ['train','validation','test']:require(load(s+'.jsonl')==[r for r in rows if r['split']==s],f'{s} inconsistent')
 for name,digest in m['sha256'].items():require(hashlib.sha256((D/name).read_bytes()).hexdigest()==digest,f'{name} hash mismatch')
 report={'status':'FAIL' if errors else 'PASS','errors':errors,'main':len(rows),'experimental':len(extra),'groups':len(groups),'by_split':dict(collections.Counter(r['split'] for r in rows)),'by_language':dict(collections.Counter(r['language'] for r in rows)),'scope':'structure only; human review and model execution not performed'}
 (D/'validation_structure.json').write_text(json.dumps(report,indent=2),encoding='utf-8');print(json.dumps(report,indent=2));return not errors
if __name__=='__main__':sys.exit(0 if check() else 1)
