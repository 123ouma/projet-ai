"""Local SmartCampus QLoRA integration candidate. No cloud or training."""
import logging
import re
import unicodedata
import time
from threading import Lock
from typing import Literal
from urllib.request import urlopen
import json
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field, ConfigDict
import arabizi_v4 as v4
import multilingual as multi

MODEL = v4.MODEL
LANG = Literal['fr', 'en', 'arabizi', 'french', 'english']
BUSINESS = Literal['orientation', 'information', 'registration', 'confirm', 'reschedule', 'cancel', 'unclear']
app = FastAPI(title='SmartCampus - QLoRA Local', version='1.0.0-rc3')
lock = Lock()
log = logging.getLogger(__name__)

class GenerateRequest(BaseModel):
    question: str = Field(min_length=1, max_length=600)
    context: str = Field(default='', max_length=2500)
    language: LANG

class UnderstandRequest(BaseModel):
    message: str = Field(min_length=1, max_length=600)
    language: LANG

class Understanding(BaseModel):
    model_config = ConfigDict(strict=True, extra='forbid')
    intent: BUSINESS
    budget_dt: int | None = Field(ge=0)
    online: bool | None
    normalized_message: str = Field(min_length=1)
    language: Literal['fr', 'en', 'arabizi']

def lang_code(lang):
    return {'french':'fr','english':'en'}.get(lang,lang)

def clean(text):
    return text.replace('<|im_start|>', '').replace('<|im_end|>', '').replace('<|endoftext|>', '').strip()

UNKNOWN = {'fr':'Je ne dispose pas de cette information dans le contexte fourni.', 'en':'I do not have that information in the provided context.', 'arabizi':'Ma 3andich ma3louma suffisante fel contexte.'}

@app.get('/health')
def health():
    try:
        with urlopen('http://127.0.0.1:11434/api/tags', timeout=5) as res:
            models = json.load(res)['models']
        available = any(m.get('name') in (MODEL, MODEL+':latest') or m.get('model') in (MODEL, MODEL+':latest') for m in models)
    except Exception as exc:
        raise HTTPException(503, 'Ollama unavailable') from exc
    return {'status':'running' if available else 'model_missing', 'model':MODEL, 'model_available':available, 'deployment':'local', 'num_gpu_requested':0, 'pipeline_version':'qlora-v4-rc3'}

@app.post('/generate')
def generate(req: GenerateRequest):
    lang = lang_code(req.language)
    q, c = clean(req.question), clean(req.context)
    if not q: raise HTTPException(422, 'Empty question')
    t = time.perf_counter()
    result = {'status':'success','question':req.question,'language':lang,'model_id':MODEL}
    try:
        with lock:
            if not c:
                result.update(response=UNKNOWN[lang], mode='missing_context', academic_intent=None, facts=None)
            elif lang == 'arabizi':
                row = v4.understand_and_answer(q,c)
                obj = row['extracted']
                result.update(response=row['arabizi_response'], mode='controlled_arabizi_v4', academic_intent=obj['intent'], facts=obj, rejected_fields=row['rejected_fields'], raw_intent=row['raw_intent'], intent_rule_applied=row['intent_rule_applied'])
                if obj['intent'] == 'other':
                    result.update(status='unsupported_topic', mode='controlled_arabizi_limited')
            else:
                # Exact previously tested few-shot message format.
                messages = [('system',multi.SYSTEM)]
                for l,ctx,question,answer in multi.EXAMPLES:
                    messages += [('user',multi.user_message(l,ctx,question)),('assistant',answer)]
                messages.append(('user',multi.user_message(lang,c,q)))
                out = multi.generate(messages)
                if out.get('done_reason') == 'length' or not out['response']:
                    raise ValueError('Empty or truncated answer')
                result.update(response=out['response'], mode='llm_free_generation', academic_intent=None, facts=None)
    except Exception as exc:
        log.exception('Local generation failed')
        raise HTTPException(502, 'Local generation failed. Check Ollama and server logs.') from exc
    result['latency_seconds'] = round(time.perf_counter()-t,3)
    return result

NLU = '''Classify the user's message alone. Return only JSON. Never perform the action. intent must be orientation (help choosing a program/career), information (asking facts), registration (request to register), confirm (confirm an appointment), reschedule (change an appointment time/date), cancel (cancel an appointment), or unclear (ambiguous). budget_dt is the latest explicitly stated budget in Tunisian dinars as an integer, or null. Do not confuse prices, years or other numbers with budgets. online is true for explicit remote preference, false for explicit rejection of online study or explicit in-person preference, null if unspecified. Respect negations and corrections. In Tunisian Arabizi, naakhrou, na5rou, n2akhrou and nbadlou date mean postpone or change, not confirm. Nconfirmi means confirm; nannuli means cancel. A request to postpone is reschedule even when phrased as a question. normalized_message is a faithful concise French reformulation without adding facts. language is the original language given in LANGUAGE; preserve it.'''

def nlu_input(lang, msg): return f'LANGUAGE: {lang}\nMESSAGE: {msg}'
NLU_EXAMPLES = [(nlu_input(l,m),dict(intent=i,budget_dt=b,online=o,normalized_message=n,language=l)) for l,m,i,b,o,n in [
    ('arabizi','Nheb nbadal date mta3 rendez-vous.','reschedule',None,None,'Je souhaite reporter mon rendez-vous.'),
    ('arabizi','Nheb n2akher el rendez-vous mte3i.','reschedule',None,None,'Je souhaite reporter mon rendez-vous.'),
    ('arabizi','Nheb nconfirmi rendez-vous mte3i.','confirm',None,None,'Je souhaite confirmer mon rendez-vous.'),
    ('arabizi','Nheb nannuli rendez-vous mte3i.','cancel',None,None,'Je souhaite annuler mon rendez-vous.'),
    ('en','I want to study online with a budget of 3000 DT. Which program fits?','orientation',3000,True,'Je cherche une formation à distance avec un budget de 3000 DT.'),
    ('en','I want to apply for a degree in mathematics.','registration',None,None,'Je souhaite m’inscrire à une formation en mathématiques.'),
    ('fr','Quels documents faut-il fournir ?','information',None,None,'Quels documents faut-il fournir ?'),
    ('fr','Je souhaite annuler mon rendez-vous.','cancel',None,None,'Je souhaite annuler mon rendez-vous.')]]

def simple_postponement(msg, lang):
    """Narrow lexical safeguard for simple positive Arabizi appointment requests.

    Full match deliberately excludes dates, negations, conditions and multiple
    actions: these still go through the model without a forced normalization.
    """
    if lang != 'arabizi':
        return None
    text = unicodedata.normalize('NFKC', msg).casefold().strip()
    text = re.sub(r'\s+', ' ', text)
    pattern = (r'(?:najmou |najjem |najm |najem |nheb |n7eb |momken )?'
               r'(?:naakhrou|naakher|na5rou|na5er|n2akhrou|n2akher|nakhrou|nakher|'
               r'nakhar|nbadlou date(?: mta3)?|nbadal date(?: mta3)?) '
               r'(?:(?:el|mon) )?rendez[ -]?vous(?: (?:mte3i|mta3i|mte3na|mta3na))?[ ?.!]*')
    if not re.fullmatch(pattern, text):
        return None
    if re.search(r'\b(?:mte3na|mta3na)\b', text):
        target = 'notre rendez-vous'
    elif re.search(r'\b(?:mte3i|mta3i|mon)\b', text):
        target = 'mon rendez-vous'
    else:
        target = 'le rendez-vous'
    if text.startswith('najmou '):
        return f'Pouvons-nous reporter {target} ?'
    if text.startswith(('najjem ', 'najm ', 'najem ', 'momken ')) or text.endswith('?'):
        return f'Puis-je reporter {target} ?'
    return f'Je souhaite reporter {target}.'


# Conservative evidence gate: do not invent a study-mode preference.
MODE_CUES = re.compile(r"\b(?:online|on[ -]site|in[ -]person|remote(?:ly)?|distance|distanciel|presentiel|en ligne|sur place|face[ -]to[ -]face|campus|physiquement|hybrid(?:e)?|virtuel(?:le)?|virtual|classroom|fel fac|fil fac|fil classe|fel classe|7oudhour(?:i)?|7odhouri|7adhouri|7adhour|hadhouri|hodhouri|bel 7oudhour)\b")

def mode_evidence(message):
    text = ''.join(c for c in unicodedata.normalize('NFKD', message.casefold()) if not unicodedata.combining(c))
    return bool(MODE_CUES.search(text))


def same_text(a, b):
    return re.sub(r'[^\w]+', '', a.casefold()) == re.sub(r'[^\w]+', '', b.casefold())


def french_retry(message):
    prompt = ('Translate the user message into French faithfully. Preserve the intent, '
              'numbers, constraints and details. Do not answer the request. Return JSON only.')
    examples = [('I would like to study mathematics.', {'normalized_message': 'Je souhaite étudier les mathématiques.'}),
                ('Can I change my appointment?', {'normalized_message': 'Puis-je modifier mon rendez-vous ?'})]
    result = v4.call(v4.chat(prompt, message, examples), v4.schema({'normalized_message': {'type':'string'}}))
    translated = result.get('normalized_message', '')
    if not isinstance(translated, str) or not translated.strip() or same_text(message, translated):
        raise ValueError('English message not translated by local model')
    return translated.strip()


@app.post('/understand')
@app.post('/api/v1/assistant/understand')
def understand(req: UnderstandRequest):
    lang, msg = lang_code(req.language),clean(req.message)
    if not msg: raise HTTPException(422, 'Empty message')
    schema = v4.schema({'intent':{'type':'string','enum':['orientation','information','registration','confirm','reschedule','cancel','unclear']},'budget_dt':{'type':['integer','null'],'minimum':0},'online':{'type':['boolean','null']},'normalized_message':{'type':'string'},'language':{'type':'string','enum':[lang]}})
    try:
        with lock:
            raw = v4.call(v4.chat(NLU,nlu_input(lang,msg),NLU_EXAMPLES),schema)
            obj = Understanding.model_validate(raw).model_dump()
            if obj['language'] != lang: raise ValueError('Wrong language label')
            normalized = simple_postponement(msg, lang)
            if normalized is not None:
                obj.update(intent='reschedule', normalized_message=normalized, budget_dt=None, online=None)
            if not mode_evidence(msg):
                obj['online'] = None
            if lang == 'en' and same_text(msg, obj['normalized_message']):
                obj['normalized_message'] = french_retry(msg)
    except Exception as exc:
        log.exception('NLU failed')
        raise HTTPException(502, 'Local NLU failed. Check Ollama and server logs.') from exc
    return {**obj,'pipeline_version':'qlora-v4-rc3','model_id':MODEL,'mock':False}
