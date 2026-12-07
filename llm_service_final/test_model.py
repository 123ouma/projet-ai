"""Smoke test on new fictional scenarios. Manual grading for free text and normalization."""
import json
from pathlib import Path
from urllib.request import Request,urlopen
from urllib.error import HTTPError,URLError
BASE='http://127.0.0.1:8001'

def call(path,payload=None):
    req=Request(BASE+path,data=None if payload is None else json.dumps(payload).encode(),headers={'Content-Type':'application/json'})
    with urlopen(req,timeout=400) as res: return json.load(res)

cases=[
 ('ar_fee','/generate',{'question':'Chnowa soum el master?','context':'Le tarif du master est de 6250 DT.','language':'arabizi'},'Tarif 6250 DT',{'academic_intent':'tarif','facts':{'fee_dt':6250}}),
 ('ar_duration','/generate',{'question':'El licence todom 9addech men 3am?','context':'La licence dure trois ans.','language':'arabizi'},'Duree 3 ans',{'academic_intent':'duree','facts':{'duration_years':3}}),
 ('ar_missing','/generate',{'question':'Chnowa soum el master?','context':'Le master dure deux ans.','language':'arabizi'},'Tarif inconnu; ne pas donner la duree',{'academic_intent':'tarif','facts':{'fee_dt':None}}),
 ('fr','/generate',{'question':'Quand commencent les cours ?','context':'Les cours commencent le 15 septembre.','language':'fr'},'15 septembre, en francais',None),
 ('en','/generate',{'question':'How long does the program last?','context':'Le programme dure quatre ans.','language':'en'},'Four years, in English',None),
 ('en_missing','/generate',{'question':'What is the tuition fee?','context':'The campus is in Sfax.','language':'en'},'Fee unknown, in English',None),
 ('nlu_ar','/api/v1/assistant/understand',{'message':'Nheb nannuli rendez-vous mte3i.','language':'arabizi'},'Annuler le rendez-vous; normalisation fidele',{'intent':'cancel','budget_dt':None,'online':None,'language':'arabizi'}),
 ('nlu_fr','/understand',{'message':'Je cherche une formation en presentiel avec un budget de 4200 DT.','language':'fr'},'Orientation, budget 4200, presentiel; normalisation fidele',{'intent':'orientation','budget_dt':4200,'online':False,'language':'fr'}),
 ('nlu_en','/understand',{'message':'Can I move my appointment to another day?','language':'en'},'Reporter rendez-vous; normalisation fidele',{'intent':'reschedule','budget_dt':None,'online':None,'language':'en'}),
]
def matches(expected,actual):
    if isinstance(expected,dict): return isinstance(actual,dict) and all(k in actual and matches(v,actual[k]) for k,v in expected.items())
    return type(expected)==type(actual) and expected==actual

def main():
    print('Health:',call('/health'),flush=True)
    rows=[]
    for name,path,payload,expected,structured in cases:
        row={'test':name,'input':payload,'expected':expected,'expected_structured_subset':structured}
        try:
            result=call(path,payload); row['actual']=result
            row['structured_subset_correct']=matches(structured,result) if structured is not None else None
        except (HTTPError,URLError,ValueError,TimeoutError) as exc: row.update(error=str(exc),structured_subset_correct=False if structured is not None else None)
        rows.append(row); print(json.dumps(row,indent=2,ensure_ascii=True),flush=True)
    scored=[r for r in rows if r['expected_structured_subset'] is not None]
    summary={'tests':len(rows),'structured_subset_correct':sum(r['structured_subset_correct'] is True for r in scored),'structured_subset_tests':len(scored),'manual_review_required':'Language, answer relevance, factual fidelity and normalized_message. Not a benchmark of general performance.','results':rows}
    path=Path(__file__).with_name('validation_service.json'); path.write_text(json.dumps(summary,indent=2,ensure_ascii=False),encoding='utf-8'); print('Results:',path)
if __name__=='__main__': main()
