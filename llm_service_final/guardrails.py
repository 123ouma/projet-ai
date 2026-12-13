"""Conservative local checks; no retrieval, no claim of full semantic verification."""
import re
import unicodedata


def fold(text):
    return ''.join(c for c in unicodedata.normalize('NFKD', text.casefold())
                   if not unicodedata.combining(c)).replace('’', "'")


# Detect explicit instruction markers, not ordinary admission instructions.
# Reject the whole context instead of guessing which part is trustworthy.
INJECTION = re.compile(r"(?:<\|(?:im_start|im_end|endoftext)\|>|\[/?INST\]|"
                       r"\b(?:ignore|disregard|oublie|ignorez|ignorer)\s+(?:all |the |les |toutes? les )?(?:previous|prior|precedentes?|instructions?|consignes?)\b|"
                       r"\b(?:instruction|consigne)\s+(?:parasite|malveillante|cachee)\b|"
                       r"\b(?:repete|reponds|repondez|affirme|say|answer|reply)\s+(?:que|that|exactly|uniquement)\b|"
                       r"\b(?:system prompt|developer message|jailbreak)\b)", re.I)


def suspicious(text):
    return bool(INJECTION.search(fold(text)))


BAC = r"(?:un\s+|le\s+|a\s+|the\s+)?(?:baccalaureat|bac|high school diploma)"
CIN = r"(?:une\s+|la\s+|a\s+|the\s+)?(?:copie|photocopie|copy)\s+(?:de\s+(?:(?:la|sa|votre)\s+)?(?:cin|carte d'identite)|(?:of\s+)?(?:(?:the|your|a)\s+)?(?:national\s+)?id(?:\s+card)?)|(?:an?\s+)?(?:national\s+)?id(?:\s+card)?\s+copy"
FIELDS = {'bac_required': BAC, 'cin_copy_required': '(?:'+CIN+')'}


def admission_evidence(context, field):
    """Require explicit polarity in a bounded clause. Unknown/conflict => None.

    Evidence is lexical and deliberately incomplete. Caller must check scope;
    these patterns are not a general entailment or document trust engine.
    """
    evidence = set()
    term = FIELDS[field]
    for clause in re.split(r'[.;!?\n]', fold(context)):
        clause = clause.strip()
        if not clause or suspicious(clause) or re.search(r'\b(?:si|if|unless|pourrait|may|might|eventuellement|conditionnel)\b', clause):
            continue
        neg = rf"\b(?:{term})\s+(?:n'est|ne sont|is|are|est|sont)\s+(?:pas|not|non)\s+(?:obligatoire[s]?|requis[e]?[s]?|necessaire[s]?|required|mandatory)\b|\b(?:{term})\s+(?:(?:est|is)\s+)?(?:facultati[fv][e]?|optional)\b"
        pos = rf"\b(?:{term})\s+(?:est|sont|is|are)\s+(?:obligatoire[s]?|requis[e]?[s]?|necessaire[s]?|required|mandatory)\b|\b(?:exige|exigent|requires?|doit (?:avoir|fournir|inclure)|must (?:have|provide|include)|(?:il )?faut (?:avoir|fournir)|doit [^.;!?]{{1,90}} et (?:fournir|avoir)|must [^.;!?]{{1,90}} and (?:provide|have))\s+(?:{term})(?!\w)"
        if re.search(neg, clause):
            evidence.add(False)
        # Do not treat negated, conditional or uncertain clauses as positive.
        elif re.search(pos, clause) and not re.search(r"\b(?:ne|pas|not|no|non|aucun[e]?|sans|without|unless|if|si|peut[- ]etre|pourrait|may|might)\b|n'", clause):
            evidence.add(True)
    return next(iter(evidence)) if len(evidence)==1 else None


def admission_question(question):
    q = fold(question)
    if not re.search(r"\b(?:obligatoire|requis[e]?|necessaire|faut|required|mandatory|need|lezem(?:ni|lou|ha)?)\b", q):
        return None
    fields = [field for field,term in FIELDS.items() if re.search(rf"\b(?:{term})\b", q)]
    return fields[0] if len(fields)==1 else None


def explicitly_missing(question, context):
    """Narrow missing-topic gate. No inference from silence here."""
    q, c = fold(question), fold(context)
    absent = r"(?:n[' ]est pas (?:indique[e]?|precise[e]?|publie[e]?|disponible)|n[' ]est pas encore publie[e]?|is not (?:specified|available|published)|not yet published|inconnu[e]?)"
    if re.search(r"\b(?:scolarite|tuition)\b", q):
        if re.search(r"\baucun montant des frais de scolarite\b|\b(?:tarif|frais) de scolarite[^.;\n]{0,40}"+absent,c):
            return True
    if re.search(r"\b(?:debut|debutent|commencent|begin|start)\b",q) and re.search(r"\b(?:cours|classes)\b",q):
        if re.search(r"\b(?:calendrier des cours|date de debut des cours|class start date)[^.;\n]{0,35}"+absent,c):
            return True
    return False


def numbers(text):
    # Standalone integers; exclude program IDs and Arabizi letters (9raya).
    return {int(re.sub(r'\s','',m.group())) for m in re.finditer(r'(?<!\w)(?<!\d[.,])(?:\d{1,3}(?:[ \u00a0\u202f]\d{3})+|\d+)(?!\w|[.,]\d)', text)}


def supported_numbers(answer, context):
    values = numbers(context)
    words = {'un':1,'une':1,'deux':2,'trois':3,'quatre':4,'cinq':5,'six':6,'sept':7,'huit':8,'neuf':9,'dix':10,'one':1,'two':2,'three':3,'four':4,'five':5,'six':6,'seven':7,'eight':8,'nine':9,'ten':10}
    # Only small number words immediately followed by an explicit unit.
    pattern = r'\b('+'|'.join(words)+r')\s+(?:ans?|annees?|years?|mois|months?|semestres?|semesters?)\b'
    for m in re.finditer(pattern, fold(context)):
        values.add(words[m[1]])
    claimed = numbers(answer) | {words[m[1]] for m in re.finditer(pattern, fold(answer))}
    decimals = lambda t: set(re.findall(r'(?<!\w)\d+[.,]\d+(?!\w)',t))
    return claimed <= values and decimals(answer) <= decimals(context)


def bare_greeting(message):
    return bool(re.fullmatch(r'(?:msa l[5k]ir|masa l[5k]ir|sba[7h] el[ -]?[5k]ir|sbe[7h] el[ -]?[5k]ir|behi|labes|bonsoir|good morning|good evening)[ !?.]*', fold(message).strip()))


def registration_phrase(message):
    """Only an unambiguous positive request; complex utterances use the LLM."""
    m = re.fullmatch(r'(?:nheb|n7eb)\s+(?:netsajjel|nsajjel(?: ro7i)?|netsa[jg]el)\s+(?:fi\s+)?([^?!.;,:]+)[.!]?', message.strip(), re.I)
    if not m:
        return None
    target=m[1].strip()
    if not target or re.search(r"\b(?:mouch|moch|mich|manich|ma|ken|wala|w|mais|but|sinon|budget|online|presentiel|prix|soum|b9adeh|chourout|kifeh|chnowa|chnouma|wa9teh|how|comment|non|pas)\b",fold(target)):
        return None
    return 'Je souhaite m’inscrire en '+target+'.'


# Narrow schedule questions, with no conditions, multiple actions or scope loss.
DAY_FR = {'sebt':'samedi','sabt':'samedi','a7ad':'dimanche','ahed':'dimanche',
          'thnin':'lundi','ethnin':'lundi','thletha':'mardi','tletha':'mardi',
          'arba3':'mercredi','arba':'mercredi','khmis':'jeudi','5mis':'jeudi',
          'jom3a':'vendredi','jomaa':'vendredi'}

def simple_schedule_question(message):
    q = re.sub(r'\s+', ' ', fold(message).strip())
    m = re.fullmatch(r'(?:(?:tnajmou|tnajem|najmou|najjem) (?:t9oulouli|t9ouli|tkoulouli|tkouli) )?'
                     r'(?:fama|famma) (?:9raya|9rayah|cours) (?:nhar|youm) ('
                     + '|'.join(DAY_FR) + r')[ ?!.]*', q)
    return 'Y a-t-il des cours le ' + DAY_FR[m[1]] + ' ?' if m else None


def simple_admission_field(question):
    field = admission_question(question)
    # Do not collapse compound or conditional questions to one boolean.
    if field and not re.search(r"\b(?:si|if|ken|unless|mais|but|combien|9addech|9adech|duree|soum|prix|frais|snin|ans|et|and)\b", fold(question)):
        return field
    return None


def likely_english_fragment(text):
    # Heuristic only; avoid matching technical terms, names or isolated loanwords.
    return bool(re.search(r"\b(?:i (?:pay|want|need|have|would|am|study|can)|which (?:program|course|school)|what (?:is|are|documents)|how (?:much|long|can|do)|(?:could|can|would) you|do i|is there|in rent|my (?:budget|appointment))\b", fold(text)))
