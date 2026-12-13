"""Evaluate raw model paths, not API or RAG. Stdlib only. Never use test rows for mining."""
import argparse,csv,json,pathlib,time,hashlib,urllib.request,statistics,collections
ROOT=pathlib.Path(__file__).resolve().parents[1]
def request(base,path,data=None,timeout=300):
 req=urllib.request.Request(base.rstrip('/')+path,data=None if data is None else json.dumps(data).encode(),headers={'Content-Type':'application/json'})
 with urllib.request.urlopen(req,timeout=timeout) as r:return json.load(r)
def chatml(messages):return ''.join(f"<|im_start|>{m['role']}\n{m['content']}<|im_end|>\n" for m in messages)+'<|im_start|>assistant\n'
def schema(row):
 t=row['task'];e=row['expected'];nullable=lambda typ:{'type':[typ,'null']}
 if t=='understand':p={'intent':{'type':'string','enum':['orientation','information','registration','confirm','reschedule','cancel','unclear']},'budget_dt':{'type':['integer','null'],'minimum':0},'online':nullable('boolean'),'normalized_message':{'type':'string'},'language':{'type':'string','enum':[row['language']]}}
 elif t=='academic_classify':p={'intent':{'type':'string','enum':['admission','duree','tarif','other']}}
 else:p={k:nullable('boolean' if k in ('bac_required','cin_copy_required') else 'integer') for k in e}
 return {'type':'object','properties':p,'required':list(p),'additionalProperties':False}
def evaluate(row,answer):
 e=row['expected'];raw=answer.strip()
 if isinstance(e,str):return {'exact_match':raw==e.strip(),'json_valid':None,'field_match':None}
 try:a=json.loads(raw)
 except (ValueError,TypeError):return {'exact_match':False,'json_valid':False,'field_match':{k:False for k in e}}
 valid=isinstance(a,dict) and set(a)==set(e)
 return {'exact_match':valid and a==e,'json_valid':valid,'field_match':{k:valid and type(a[k]) is type(v) and a[k]==v for k,v in e.items()}}
def main():
 p=argparse.ArgumentParser();p.add_argument('--split',choices=['train','validation','test'],default='train');p.add_argument('--model',default='smartcampus-qlora-chat');p.add_argument('--url',default='http://127.0.0.1:11434');p.add_argument('--output',required=True,type=pathlib.Path);p.add_argument('--data-dir',type=pathlib.Path,default=ROOT/'data');p.add_argument('--limit',type=int);p.add_argument('--mine',action='store_true');p.add_argument('--temperature',type=float,default=0);p.add_argument('--num-gpu',type=int,default=0);a=p.parse_args()
 if a.mine and a.split!='train':p.error('Mining is restricted to train.')
 if a.temperature!=0 and not a.mine:p.error('Nonzero temperature is for mining only.')
 if a.split=='test' and not (a.data_dir/'review_manifest.json').exists():p.error('Freeze human-reviewed data before final baseline/test.')
 if a.split=='test' and a.limit is not None:p.error('Run the entire held-out split for final evaluation.')
 path=a.data_dir/f'{a.split}.jsonl';rows=[json.loads(l) for l in path.read_text(encoding='utf-8').splitlines() if l.strip()];rows=rows[:a.limit] if a.limit is not None else rows
 if not rows: p.error('Empty input.')
 if any(r['split']!=a.split for r in rows):p.error('Split mismatch.')
 tags=request(a.url,'/api/tags');models=[m for m in tags['models'] if m.get('name') in (a.model,a.model+':latest') or m.get('model') in (a.model,a.model+':latest')]
 if not models:p.error(f'Model not found: {a.model}')
 a.output.mkdir(parents=True,exist_ok=False)
 config={'model':a.model,'digest':models[0].get('digest'),'split':a.split,'data_sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'temperature':a.temperature,'num_gpu':a.num_gpu,'num_ctx':2048,'keep_alive':'2m','seed':42,'protocol':'raw ChatML; HTTP wall latency; one warm-up; same options for all compared models; not RC7 API latency','mine':a.mine,'limit':a.limit}
 (a.output/'run_config.json').write_text(json.dumps(config,indent=2),encoding='utf-8')
 def payload(row):
  gen=row['task'].startswith('generate');opts={'temperature':a.temperature,'seed':42,'num_gpu':a.num_gpu,'num_ctx':2048,'num_predict':96 if gen else 128,'stop':['<|im_end|>','<|im_start|>','<|endoftext|>']}
  if gen:opts['repeat_penalty']=1.1
  d={'model':a.model,'prompt':chatml(row['prompt']),'raw':True,'stream':False,'keep_alive':'2m','options':opts}
  if not gen:d['format']=schema(row)
  return d
 # Warm-up excluded from results.
 request(a.url,'/api/generate',{'model':a.model,'prompt':'Hello','stream':False,'keep_alive':'2m','options':{'num_predict':1,'num_ctx':2048,'num_gpu':a.num_gpu}})
 results=[];failures=0
 with (a.output/'outputs.jsonl').open('w',encoding='utf-8') as out,(a.output/'mined_candidates.jsonl').open('w',encoding='utf-8') as mined:
  for i,row in enumerate(rows,1):
   t=time.perf_counter();r={k:row.get(k) for k in ['id','group','split','language','task','question','context','expected']}
   try:
    answer=request(a.url,'/api/generate',payload(row));text=answer.get('response','');r.update(latency_seconds=round(time.perf_counter()-t,4),response=text,done_reason=answer.get('done_reason'),prompt_eval_count=answer.get('prompt_eval_count'),eval_count=answer.get('eval_count'),**evaluate(row,text));r['status']='ok' if text.strip() and answer.get('done_reason')!='length' else 'truncated_or_empty';failures=0
    if a.mine and r['status']=='ok' and not r['exact_match']:
     mined.write(json.dumps({'id':row['id'],'split':'train','candidate_rejected':text,'chosen':row['chosen'][0]['content'],'status':'requires_human_review_not_automatically_wrong','model_digest':config['digest']},ensure_ascii=False)+'\n');mined.flush()
   except Exception as exc:r.update(status='error',error=str(exc),latency_seconds=round(time.perf_counter()-t,4));failures+=1
   results.append(r);out.write(json.dumps(r,ensure_ascii=False)+'\n');out.flush();print(f"{i}/{len(rows)} {row['id']} {r['status']} {r['latency_seconds']}s",flush=True)
   if failures>=3:print('Three consecutive errors: aborting, report partial.');break
 with (a.output/'human_review.csv').open('w',encoding='utf-8-sig',newline='') as f:
  cols=['id','language','task','question','context','expected','response','hallucinated','claims_total','claims_supported','relevance_0_2','language_ok','concise_ok','notes'];w=csv.DictWriter(f,fieldnames=cols,extrasaction='ignore');w.writeheader()
  for r in results:
   if r['status']=='ok' and r['task'].startswith('generate'):w.writerow(r)
 print('Outputs:',a.output)
if __name__=='__main__':main()
