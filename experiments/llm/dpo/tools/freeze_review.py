"""Apply explicit human decisions; never silently accept a draft preference."""
import argparse,csv,json,pathlib,hashlib,collections
ROOT=pathlib.Path(__file__).resolve().parents[1]
p=argparse.ArgumentParser();p.add_argument('--review',type=pathlib.Path,default=ROOT/'data'/'review_preferences.csv');p.add_argument('--out',type=pathlib.Path,required=True);p.add_argument('--reviewer',required=True);a=p.parse_args()
rows=[json.loads(l) for l in (ROOT/'data'/'preferences_all.jsonl').read_text(encoding='utf8').splitlines() if l.strip()];dec={r['id']:r for r in csv.DictReader(a.review.open(encoding='utf-8-sig'))};out=[];pending=[]
for r in rows:
 h=dec.get(r['id'],{});decision=h.get('decision','').strip().lower()
 if decision not in ('approve','reject'):pending.append(r['id']);continue
 if decision=='reject':continue
 for k in ['chosen','rejected']:
  edit=h.get('corrected_'+k,'').strip()
  if edit:r[k][0]['content']=edit
 if r['chosen']==r['rejected']:raise SystemExit(f'{r["id"]}: identical preferences')
 if isinstance(r['expected'],dict):
  for k in ['chosen','rejected']:
   v=json.loads(r[k][0]['content']);
   if not isinstance(v,dict) or set(v)!=set(r['expected']):raise SystemExit(f'{r["id"]}: incorrect JSON fields')
  r['expected']=json.loads(r['chosen'][0]['content'])
 else:r['expected']=r['chosen'][0]['content']
 r['review_status']='human_approved';r['reviewer']=a.reviewer;out.append(r)
if pending:raise SystemExit(f'{len(pending)} pending main rows. Complete review first.')
for s in ['train','validation','test']:
 if not all(any(r['split']==s and r['language']==l for r in out) for l in ['fr','en','arabizi']):raise SystemExit(f'{s}: missing language')
a.out.mkdir(parents=True,exist_ok=False)
for s in ['train','validation','test']:(a.out/f'{s}.jsonl').write_text(''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in out if r['split']==s),encoding='utf8')
m={'reviewer':a.reviewer,'counts':dict(collections.Counter(r['split'] for r in out)),'review_sha256':hashlib.sha256(a.review.read_bytes()).hexdigest(),'sha256':{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in a.out.glob('*.jsonl')}};(a.out/'review_manifest.json').write_text(json.dumps(m,indent=2),encoding='utf8');print(m)
