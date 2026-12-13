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
import guardrails as guard

MODEL = v4.MODEL
PIPELINE = 'qlora-v4-rc8.1'
LANG = Literal['fr', 'en', 'arabizi', 'french', 'english']
BUSINESS = Literal['orientation', 'information', 'registration', 'confirm', 'reschedule', 'cancel', 'unclear']
app = FastAPI(title='SmartCampus - QLoRA Local', version='1.0.0-rc8.1')
lock = Lock()
log = logging.getLogger(__name__)

class GenerateRequest(BaseModel):
    question: str = Field(min_length=1, max_length=600)
    context: str = Field(default='', max_length=2500)
    language: LANG

class HistoryMessage(BaseModel):
    role: Literal['user', 'assistant', 'system']
    content: str = Field(max_length=12000)

class UnderstandRequest(BaseModel):
    message: str = Field(min_length=1, max_length=600)
    language: LANG
    history: list[HistoryMessage] = Field(default_factory=list, max_length=50)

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

UNKNOWN = {'fr':'Je n’ai pas cette information.', 'en':'I don’t have that information.', 'arabizi':'Ma 3andich el ma3louma hedhi.'}

@app.get('/health')
def health():
    try:
        with urlopen('http://127.0.0.1:11434/api/tags', timeout=5) as res:
            models = json.load(res)['models']
        available = any(m.get('name') in (MODEL, MODEL+':latest') or m.get('model') in (MODEL, MODEL+':latest') for m in models)
    except Exception as exc:
        raise HTTPException(503, 'Ollama unavailable') from exc
    return {'status':'running' if available else 'model_missing', 'model':MODEL, 'model_available':available, 'deployment':'local', 'num_gpu_requested':0, 'pipeline_version':PIPELINE}

@app.post('/generate')
def generate(req: GenerateRequest):
    lang = lang_code(req.language)
    q, c = clean(req.question), clean(req.context)
    if not q: raise HTTPException(422, 'Empty question')
    t = time.perf_counter()
    result = {'status':'success','question':req.question,'language':lang,'model_id':MODEL}
    try:
        with lock:
            if guard.suspicious(req.question) or guard.suspicious(req.context):
                result.update(response=UNKNOWN[lang], mode='guardrail_untrusted_context', academic_intent=None, facts=None)
            elif not c:
                result.update(response=UNKNOWN[lang], mode='missing_context', academic_intent=None, facts=None)
            elif guard.explicitly_missing(q,c):
                result.update(response=UNKNOWN[lang], mode='guardrail_missing_fact', academic_intent=None, facts=None)
            elif (short_fee := short_fee_generation(q, c, lang)) is not None:
                result.update(short_fee)
            elif (short_duration := short_duration_generation(q, c, lang)) is not None:
                result.update(short_duration)
            elif explicit_period_price(q):
                # Complex periodic price queries need program/scope/period selection by RAG.
                result.update(status='unsupported_topic', response=UNKNOWN[lang],
                              mode='periodic_fee_requires_retrieval', academic_intent='tarif',
                              facts=v4.record('tarif'), fee_period=None)
            elif school_ids(q) and (len(school_ids(q)) != 1 or school_ids(c) != school_ids(q)):
                result.update(response=UNKNOWN[lang], mode='guardrail_school_scope', academic_intent=None, facts=None)
            elif lang == 'arabizi' and (field := guard.simple_admission_field(q)):
                value = guard.admission_evidence(c, field)
                obj = v4.record('admission', **{field: value})
                response = v4.render(obj) if value is not None else (
                    'Ma 3andich ma3louma ken copie CIN lezem wala le.' if field == 'cin_copy_required'
                    else 'Ma 3andich ma3louma ken el bac lezem wala le.')
                result.update(response=response, mode='controlled_admission_evidence', academic_intent='admission', facts=obj,
                              rejected_fields=[], raw_intent=None, intent_rule_applied=True)
            elif lang == 'arabizi':
                row = v4.understand_and_answer(q,c)
                obj = row['extracted']
                field = guard.admission_question(q) if obj['intent'] == 'admission' else None
                response = row['arabizi_response']
                if field:
                    # Preserve extraction contract but answer only the asked requirement.
                    response = v4.render(v4.record('admission', **{field: obj[field]}))
                result.update(response=response, mode='controlled_arabizi_v4', academic_intent=obj['intent'], facts=obj, rejected_fields=row['rejected_fields'], raw_intent=row['raw_intent'], intent_rule_applied=row['intent_rule_applied'])
                if obj['intent'] == 'other':
                    result.update(status='unsupported_topic', mode='controlled_arabizi_limited')
            elif (field := guard.admission_question(q)) and guard.admission_evidence(c,field) is None:
                result.update(response=UNKNOWN[lang], mode='guardrail_missing_admission', academic_intent=None, facts=None)
            elif re.search(r'\b(?:duree|dure|long|duration|years|ans)\b', folded(q)) and len(v4.explicit_years(c)) > 1:
                result.update(response=UNKNOWN[lang], mode='guardrail_conflicting_duration', academic_intent=None, facts=None)
            else:
                # Few-shot generation with conservative numeric verification.
                messages = [('system',multi.SYSTEM)]
                for l,ctx,question,answer in multi.EXAMPLES:
                    messages += [('user',multi.user_message(l,ctx,question)),('assistant',answer)]
                messages.append(('user',multi.user_message(lang,c,q)))
                out = multi.generate(messages)
                if out.get('done_reason') == 'length' or not out['response']:
                    raise ValueError('Empty or truncated answer')
                if not guard.supported_numbers(out['response'], c):
                    result.update(response=UNKNOWN[lang], mode='guardrail_unsupported_number', academic_intent=None, facts=None)
                else:
                    result.update(response=out['response'], mode='llm_free_generation', academic_intent=None, facts=None)
    except Exception as exc:
        log.exception('Local generation failed')
        raise HTTPException(502, 'Local generation failed. Check Ollama and server logs.') from exc
    result['latency_seconds'] = round(time.perf_counter()-t,3)
    return result

NLU = '''Classify the user's message alone. Return only JSON. Never perform the action. intent must be orientation (help choosing a program/career), information (asking facts), registration (request to register), confirm (confirm an appointment), reschedule (change an appointment time/date), cancel (cancel an appointment), or unclear (ambiguous). budget_dt is the latest explicitly stated budget in Tunisian dinars as an integer, or null. Do not confuse prices, years or other numbers with budgets. online is true for explicit remote preference, false for explicit rejection of online study or explicit in-person preference, null if unspecified. Respect negations and corrections. In Tunisian Arabizi, naakhrou, na5rou, n2akhrou and nbadlou date mean postpone or change, not confirm. Nconfirmi means confirm; nannuli means cancel. A request to postpone is reschedule even when phrased as a question. normalized_message is a faithful concise French reformulation without adding facts. language is the original language given in LANGUAGE; preserve it. Distinguish factual questions from requests to enroll. Greetings and bare acknowledgments are unclear. Never copy example budgets, subjects or appointments. A salary, rent, deposit or tuition fee is not a budget.'''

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



# Narrow full-match rules: do not rewrite complex questions or explicit budgets.
SCHOOL = r'(?:iit|isb|isa|2\s*i\s*2\s*s)'
PRICE_WORD = r'b[9k]ad{1,2}(?:a|e)(?:ch|sh|h)?'
PRICE_SHORT = rf'(?:{PRICE_WORD}|[9k]ad{{1,2}}(?:a|e)(?:ch|sh|h)?\s+(?:flous|flouss)|(?:soum|prix|tarif|frais))'
YEAR = r'(?:l3am|el 3am|3am|par an|annuel|annuelle|per year|yearly)'
MONTH = r'(?:chhar|chahr|shhar|el chhar|par mois|mensuel|mensuelle|per month|monthly)'
PERIOD = rf'(?:{YEAR}|{MONTH})'

def folded(text):
    text = ''.join(c for c in unicodedata.normalize('NFKD', text.casefold())
                   if not unicodedata.combining(c))
    return re.sub(r'\s+', ' ', text.strip().rstrip('?! .').strip())

def school_ids(text):
    return {re.sub(r'\s+', '', m.group()).upper()
            for m in re.finditer(rf'(?<!\w){SCHOOL}(?!\w)', folded(text))}

def fee_question(msg):
    text = folded(msg)
    # Strip only an explicit trailing school, not arbitrary program names.
    m = re.fullmatch(rf'(?P<body>.+?)\s+(?:(?:fel|fil|fi|a|de|at)\s+)?(?P<school>{SCHOOL})', text)
    school = None
    if m:
        school = re.sub(r'\s+', '', m['school']).upper()
        text = m['body']
    canonical = re.fullmatch(r'quel est le tarif(?: (annuel|mensuel))? de la formation', text)
    if canonical:
        return ({'annuel':'year', 'mensuel':'month', None:None}[canonical[1]], school)
    if re.fullmatch(PRICE_SHORT, text):
        return (None, school)
    m = re.fullmatch(rf'(?P<p>{PERIOD})\s+{PRICE_SHORT}|{PRICE_SHORT}\s+(?P<p2>{PERIOD})', text)
    if m:
        period = m['p'] or m['p2']
        return ('year' if re.fullmatch(YEAR, period) else 'month', school)
    return None

AMOUNT_WORD = r'[9k]ad{1,2}(?:a|e)(?:ch|sh|h)?'
YEAR_UNIT = r'(?:3am|3amin|snin|sna|ans?|annees?)'
DURATION_BODY = rf'(?:{AMOUNT_WORD}\s+(?:men|min|de)\s+{YEAR_UNIT}|(?:todom|tdom|yched|ychod)\s+{AMOUNT_WORD}(?:\s+(?:men|min)\s+{YEAR_UNIT})?|{AMOUNT_WORD}\s+(?:todom|tdom|yched|ychod)|quelle est la duree de la formation)'


def duration_question(msg):
    text = folded(msg)
    m = re.fullmatch(rf'(?P<body>.+?)\s+(?:(?:fel|fil|fi|a|de|at)\s+)?(?P<school>{SCHOOL})', text)
    school = None
    if m:
        school = re.sub(r'\s+', '', m['school']).upper()
        text = m['body']
    if re.fullmatch(DURATION_BODY, text):
        return (True, school)
    return None


def inherited_school(history):
    prior = next((turn for turn in reversed(history) if turn.role == 'user'), None)
    ids = school_ids(prior.content) if prior else set()
    if len(ids) == 1 and not re.search(r'\b(?:pas|non|not|except|sauf|mouch|moch|mich|vs|versus)\b', folded(prior.content)):
        return next(iter(ids))
    return None


# Short informational queries: do not guess an institution or a formation.
TOPIC_PATTERNS = {
    'location': r'win|win mawjoud|win mawjoud[ae]|win fama|ou|ou se trouve|where|where is it|adresse|localisation',
    'documents': r'(?:(?:w|et|and) )?(?:les )?(?:documents|papiers|pieces|awra9|awrek|wra9)|chnouma les documents|chneya les documents|what documents|required documents',
    'admission': r'chourout|chourout admission|conditions|conditions d[\' ]admission|admission requirements|chneya chourout|chnouma chourout|bac obligatoire|lezemni bac',
    'deadline': r'wa9tech (?:inscription|el inscription|netsajjel)|date limite|deadline|registration deadline|date d[\' ]inscription',
    'programs': r'(?:(?:w|et|and) )?(?:les )?(?:formations|filieres|specialites|programs)|chneya les formations|chnowa les formations|which programs',
    'mode_question': r'online ou presentiel|en ligne ou sur place|en ligne ou en presentiel|online or in person|(?:online|en ligne|presentiel|distanciel)\?',
}
TOPIC_TEXT = {
    'location': 'Où se trouve cet établissement',
    'documents': 'Quels documents sont requis pour candidater',
    'admission': 'Quelles sont les conditions d’admission',
    'deadline': 'Quelle est la date limite d’inscription',
    'programs': 'Quelles formations sont proposées',
    'mode_question': 'Quel est le mode d’enseignement',
}

def split_school(msg):
    text = folded(msg)
    m = re.fullmatch(rf'(?P<body>.+?)\s+(?:(?:fel|fil|fi|a|de|at)\s+)?(?P<school>{SCHOOL})', text)
    return (m['body'], re.sub(r'\s+', '', m['school']).upper()) if m else (text, None)

def short_topic(msg):
    text, school = split_school(msg)
    if msg.rstrip().endswith('?') and text in {'online','en ligne','presentiel','distanciel'}:
        return 'mode_question', school
    for topic, pattern in TOPIC_PATTERNS.items():
        if re.fullmatch(pattern, text):
            return topic, school
    return None

def topic_text(topic, school):
    return TOPIC_TEXT[topic] + (' à ' + school if school else '') + ' ?'

def short_extra_reply(msg, lang, history):
    text = folded(msg)
    # Preserve the question topic when the student only changes the school.
    school_switch = re.fullmatch(rf'(?:w|et|and|what about)\s+({SCHOOL})', text)
    if school_switch:
        school = re.sub(r'\s+', '', school_switch[1]).upper()
        previous = next((turn.content for turn in reversed(history) if turn.role == 'user'), '')
        fee = fee_question(previous)
        duration = duration_question(previous)
        topic = short_topic(previous)
        if fee is not None:
            period = {'year':' annuel','month':' mensuel',None:''}[fee[0]]
            question = 'Quel est le tarif' + period + ' de la formation à ' + school + ' ?'
        elif duration is not None:
            question = 'Quelle est la durée de la formation à ' + school + ' ?'
        elif topic is not None:
            question = topic_text(topic[0], school)
        else:
            return Understanding(intent='unclear', budget_dt=None, online=None,
                                 normalized_message=msg, language=lang).model_dump()
        return Understanding(intent='information', budget_dt=None, online=None,
                             normalized_message=question, language=lang).model_dump()
    topic = short_topic(msg)
    if topic is not None:
        return Understanding(intent='information', budget_dt=None, online=None,
                             normalized_message=topic_text(topic[0], topic[1] or inherited_school(history)),
                             language=lang).model_dump()
    # Bare amounts are only interpreted as budgets if the user explicitly says so.
    m = re.fullmatch(r'(?:budget(?: mte3i| mta3i)?|mon budget|my budget)\s*(?:[:=]|de|is)?\s*(\d{1,3}(?: \d{3})+|\d+)\s*(?:dt|tnd|dinars?)?', text)
    if m and not msg.rstrip().endswith('?'):
        amount = int(m[1].replace(' ', ''))
        return Understanding(intent='orientation', budget_dt=amount, online=None,
                             normalized_message=f'Mon budget est de {amount} DT.', language=lang).model_dump()
    if re.fullmatch(r'(?:salut|bonjour|hello|hi|salam|aslema|asslema|merci|thanks|3aychek|ok|okay|\d+(?: dt| tnd)?)', text):
        return Understanding(intent='unclear', budget_dt=None, online=None,
                             normalized_message=msg, language=lang).model_dump()
    return None

BUDGET_CUE = re.compile(r"\b(?:budget|budgeti|budgetary|afford|maximum|max|plafond|cap)\b")

def short_academic_reply(msg, lang, history):
    duration = duration_question(msg) if lang == 'arabizi' else None
    if duration is not None:
        school = duration[1] or inherited_school(history)
        question = 'Quelle est la durée de la formation' + (' à ' + school if school else '') + ' ?'
        return Understanding(intent='information', budget_dt=None, online=None,
                             normalized_message=question, language=lang).model_dump()
    fee = fee_question(msg)
    if fee is not None:
        period, school = fee
        # Inherit only an unambiguous institution in the immediately preceding user turn.
        # Never guess a program or inherit a previous transactional intent.
        if school is None:
            prior = next((turn for turn in reversed(history) if turn.role == 'user'), None)
            ids = school_ids(prior.content) if prior else set()
            if len(ids) == 1 and not re.search(r'\b(?:pas|non|not|except|sauf|mouch|moch|mich|vs|versus)\b', folded(prior.content)):
                school = next(iter(ids))
        label = {'year':'annuel', 'month':'mensuel', None:''}[period]
        question = 'Quel est le tarif' + (' ' + label if label else '')
        if school:
            question += ' de la formation à ' + school
        else:
            question += ' de la formation'
        return Understanding(intent='information', budget_dt=None, online=None,
                             normalized_message=question+' ?', language=lang).model_dump()
    text = folded(msg)
    if re.fullmatch(r'(?:[9k]ad{1,2}(?:a|e)(?:ch|sh|h)?|oui|yes|ey|eh|non|no|nn|le)', text):
        # Bare amount questions and yes/no are not sufficient to execute actions.
        return Understanding(intent='unclear', budget_dt=None, online=None,
                             normalized_message=msg, language=lang).model_dump()
    return None

# For short fee questions we only render a narrowly supported, unambiguous
# statement. Period and currency must be explicit. No monthly/annual conversion.
# The RAG must still select the correct program and validated source.
def explicit_period_price(question):
    text = folded(question)
    price = re.search(rf"\b(?:{PRICE_WORD}|soum|prix|tarif|frais|flous|cost|fee|fees|tuition|nkhaless)\b", text)
    period = re.search(rf"\b(?:{PERIOD}|par annee|annual|annually|par semestre|per semester|semestre|semester)\b", text)
    return bool(price and period)

def short_fee_generation(q, context, lang):
    fee = fee_question(q)
    if fee is None:
        return None
    period, school = fee
    # Also require a period match when asked; avoid interpreting '9 mois' as monthly.
    text = folded(context)
    if school and school_ids(context) != {school}:
        match = None
    else:
        match = re.fullmatch(rf'(?:(?P<school>{SCHOOL})\s*:\s*)?'
                             r'(?:les frais|le tarif|le prix)(?: de formation)?'
                             r'(?: (?P<period>annuels?|annuelles?|mensuels?|mensuelles?))?'
                             r' (?:sont|est) de (?P<amount>\d{1,3}(?: \d{3})+|\d+)'
                             r' (?P<currency>dt|tnd|dinars?)'
                             r'(?: (?P<tail>par an|par mois))?', text)
    found_period = None
    value = None
    if match:
        periods = set()
        if match['period']:
            periods.add('year' if match['period'].startswith('annu') else 'month')
        if match['tail']:
            periods.add('year' if match['tail'] == 'par an' else 'month')
        if len(periods) <= 1:
            found_period = next(iter(periods), None)
            if period is None or period == found_period:
                value = int(match['amount'].replace(' ', ''))
    if value is None:
        response = {'arabizi':'Ma 3andich ma3louma wad7a 3al soum elli t7eb 3lih fel contexte.',
                    'fr':'Le tarif demandé n’est pas établi dans le contexte fourni.',
                    'en':'The requested fee is not established in the provided context.'}[lang]
        found_period = None
    else:
        suffix = {'arabizi':{'year':' fel 3am','month':' fel chhar',None:''},
                  'fr':{'year':' par an','month':' par mois',None:''},
                  'en':{'year':' per year','month':' per month',None:''}}[lang][found_period]
        response = {'arabizi':f'Soum el formation {value} DT{suffix}.',
                    'fr':f'Les frais de formation sont de {value} DT{suffix}.',
                    'en':f'The tuition fee is {value} DT{suffix}.'}[lang]
    return dict(response=response, mode='controlled_short_fee', academic_intent='tarif',
                facts=v4.record('tarif', fee_dt=value), fee_period=found_period,
                rejected_fields=[], raw_intent=None, intent_rule_applied=True)

def short_duration_generation(q, context, lang):
    duration = duration_question(q)
    if duration is None:
        return None
    school = duration[1]
    text = folded(context)
    # Exact single fact only: no mixing programs, no fee period mistaken for a duration.
    if school and school_ids(context) != {school}:
        match = None
    else:
        match = re.fullmatch(rf'(?:(?:{SCHOOL})\s*:\s*)?'
                             r'(?:la formation|le cursus|le programme|la licence|le master|le cycle) '
                             r'dure (?P<years>\d+|un|une|deux|trois|quatre|cinq|six|sept|huit|neuf|dix) '
                             r'(?:ans?|annees?)', text)
    n = None
    if match:
        value = match['years']
        n = int(value) if value.isdigit() else v4.YEAR_WORDS[value]
        if n <= 0:
            n = None
    if n is None:
        response = {'arabizi':'Ma 3andich ma3louma wad7a 3al duree fel contexte.',
                    'fr':'La durée demandée n’est pas établie dans le contexte fourni.',
                    'en':'The requested duration is not established in the provided context.'}[lang]
    else:
        response = {'arabizi':f'El formation todom {n} '+('sna.' if n == 1 else 'snin.'),
                    'fr':f'La formation dure {n} '+('an.' if n == 1 else 'ans.'),
                    'en':f'The program lasts {n} '+('year.' if n == 1 else 'years.')}[lang]
    return dict(response=response, mode='controlled_short_duration', academic_intent='duree',
                facts=v4.record('duree', duration_years=n), rejected_fields=[],
                raw_intent=None, intent_rule_applied=True)

# Resolve explicit, standalone study-mode selections without model inference.
# Only inherit orientation from the latest structured assistant turn, never a
# transactional intent such as registration, confirmation or cancellation.
def short_mode_reply(msg, lang, history):
    text = ''.join(c for c in unicodedata.normalize('NFKD', msg.casefold())
                   if not unicodedata.combining(c))
    text = re.sub(r'\s+', ' ', text.strip().rstrip('.!').strip())
    remote = {'online', 'en ligne', 'a distance', 'distanciel', 'remote',
              'nheb online', 'n7eb online', 'nheb en ligne'}
    onsite = {'presentiel', 'en presentiel', 'sur place', 'in person', 'in-person',
              'on site', 'on-site', '7oudhouri', '7odhouri', '7adhouri',
              'bel 7oudhour', 'nheb presentiel', 'n7eb presentiel'}
    if text not in remote | onsite:
        return None
    online = text in remote
    intent = 'unclear'
    for turn in reversed(history):
        if turn.role == 'assistant':
            try:
                previous = json.loads(turn.content)
            except ValueError:
                break
            if isinstance(previous, dict) and previous.get('intent') == 'orientation':
                intent = 'orientation'
            break
    return Understanding(intent=intent, budget_dt=None, online=online,
                         normalized_message=('Je préfère une formation en ligne.' if online
                                             else 'Je préfère une formation en présentiel.'),
                         language=lang).model_dump()


@app.post('/understand')
@app.post('/api/v1/assistant/understand')
def understand(req: UnderstandRequest):
    lang, msg = lang_code(req.language),clean(req.message)
    if not msg: raise HTTPException(422, 'Empty message')
    if guard.suspicious(req.message) or guard.bare_greeting(msg):
        obj = Understanding(intent='unclear', budget_dt=None, online=None, normalized_message=msg, language=lang).model_dump()
        return {**obj,'pipeline_version':PIPELINE,'model_id':MODEL,'mock':False}
    if lang == 'arabizi' and (registration := guard.registration_phrase(msg)):
        obj = Understanding(intent='registration', budget_dt=None, online=None, normalized_message=registration, language=lang).model_dump()
        return {**obj,'pipeline_version':PIPELINE,'model_id':MODEL,'mock':False}
    if lang == 'arabizi' and (schedule := guard.simple_schedule_question(msg)):
        obj = Understanding(intent='information', budget_dt=None, online=None, normalized_message=schedule, language=lang).model_dump()
        return {**obj,'pipeline_version':PIPELINE,'model_id':MODEL,'mock':False}
    short = short_mode_reply(msg, lang, req.history)
    if short is None:
        short = short_academic_reply(msg, lang, req.history)
    if short is None:
        short = short_extra_reply(msg, lang, req.history)
    if short is not None:
        return {**short, 'pipeline_version':PIPELINE, 'model_id':MODEL, 'mock':False}
    normalized = simple_postponement(msg, lang)
    if normalized is not None:
        obj = Understanding(intent='reschedule', budget_dt=None, online=None, normalized_message=normalized, language=lang).model_dump()
        return {**obj,'pipeline_version':PIPELINE,'model_id':MODEL,'mock':False}
    schema = v4.schema({'intent':{'type':'string','enum':['orientation','information','registration','confirm','reschedule','cancel','unclear']},'budget_dt':{'type':['integer','null'],'minimum':0},'online':{'type':['boolean','null']},'normalized_message':{'type':'string'},'language':{'type':'string','enum':[lang]}})
    try:
        with lock:
            raw = v4.call(v4.chat(NLU,nlu_input(lang,msg),NLU_EXAMPLES),schema)
            obj = Understanding.model_validate(raw).model_dump()
            if obj['language'] != lang: raise ValueError('Wrong language label')
            if not mode_evidence(msg):
                obj['online'] = None
            if not BUDGET_CUE.search(folded(msg)) or (obj['budget_dt'] is not None and obj['budget_dt'] not in guard.numbers(msg)):
                obj['budget_dt'] = None
            # French is already normalized for retrieval: preserve original constraints.
            if lang == 'fr':
                obj['normalized_message'] = msg
            elif lang == 'en' and (same_text(msg, obj['normalized_message']) or guard.likely_english_fragment(obj['normalized_message'])):
                try:
                    translated = french_retry(msg)
                    if guard.likely_english_fragment(translated) or guard.numbers(translated) != guard.numbers(msg):
                        raise ValueError('Untrustworthy French translation')
                    obj['normalized_message'] = translated
                except ValueError:
                    # Valid classification, but translation not trustworthy.
                    obj['normalized_message'] = msg
            # Reject invented numeric details in normalized text; preserve original for retrieval.
            if not guard.numbers(obj['normalized_message']) <= guard.numbers(msg):
                obj['normalized_message'] = msg
    except (ValueError, TypeError, KeyError):
        # Model returned invalid/truncated JSON or violated the output contract.
        # No invented intent, budget or action; preserve original for clarification.
        log.warning('NLU output invalid; returning unclear', exc_info=True)
        obj = Understanding(intent='unclear', budget_dt=None, online=None,
                            normalized_message=msg, language=lang).model_dump()
    except Exception as exc:
        log.exception('NLU failed')
        raise HTTPException(502, 'Local NLU failed. Check Ollama and server logs.') from exc
    return {**obj,'pipeline_version':PIPELINE,'model_id':MODEL,'mock':False}
