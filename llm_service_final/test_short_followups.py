"""Regression tests for RC7. Run with unittest; Ollama calls are mocked."""
import unittest
from unittest.mock import patch
from fastapi.testclient import TestClient
import api

class FollowupTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(api.app)
        self.history = [
            {'role':'user','content':'Nheb orientation fi IA, budget 4000 dt'},
            {'role':'assistant','content':'{"intent":"orientation","budget_dt":4000,"online":null}'}]

    def check_mode(self, text, lang, expected, history=None, intent='unclear', path='/understand'):
        payload = {'message':text, 'language':lang}
        if history is not None: payload['history'] = history
        with patch.object(api.v4, 'call', side_effect=AssertionError('Must not call Ollama')) as call:
            r = self.client.post(path,json=payload)
            self.assertEqual(r.status_code,200,r.text)
            call.assert_not_called()
        data = r.json()
        self.assertEqual(data['intent'],intent)
        self.assertIs(data['online'],expected)
        self.assertIsNone(data['budget_dt'])
        self.assertEqual(data['pipeline_version'],'qlora-v4-rc7')

    def test_online_with_history(self): self.check_mode('online','arabizi',True,self.history,'orientation')
    def test_online_without_history(self): self.check_mode('online','arabizi',True)
    def test_french(self): self.check_mode('Présentiel !','fr',False,self.history,'orientation')
    def test_english_alias(self): self.check_mode('In person','en',False,self.history,'orientation','/api/v1/assistant/understand')
    def test_transaction_not_inherited(self):
        self.check_mode('online','en',True,[{'role':'assistant','content':'{"intent":"cancel"}'}])
    def test_question_not_a_selection(self): self.assertIsNone(api.short_mode_reply('online?', 'en', []))
    def test_negation_not_a_selection(self): self.assertIsNone(api.short_mode_reply('not online', 'en', []))
    def test_full_message_model_path(self):
        result = dict(intent='orientation',budget_dt=4000,online=None,normalized_message='Je cherche une formation en IA avec un budget de 4000 DT.',language='arabizi')
        with patch.object(api.v4,'call',return_value=result) as call:
            r=self.client.post('/understand',json={'message':'Nheb orientation fi IA, budget 4000 dt','language':'arabizi'})
        self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(r.json()['budget_dt'],4000)
        call.assert_called_once()
    def test_real_failure_not_hidden(self):
        with patch.object(api.v4,'call',side_effect=OSError('Ollama offline')):
            r=self.client.post('/understand',json={'message':'I need help choosing a program','language':'en'})
        self.assertEqual(r.status_code,502)

class AcademicFollowupTests(unittest.TestCase):
    def setUp(self): self.client = TestClient(api.app)

    def nlu(self, question, history=None, language='arabizi'):
        with patch.object(api.v4,'call',side_effect=AssertionError('No inference expected')) as call:
            r = self.client.post('/understand',json={'message':question,'language':language,'history':history or []})
            self.assertEqual(r.status_code,200,r.text)
            call.assert_not_called()
        return r.json()

    def gen(self, question, context, lang='arabizi'):
        with patch.object(api.v4,'call',side_effect=AssertionError('No inference expected')) as call:
            r = self.client.post('/generate',json={'question':question,'context':context,'language':lang})
            self.assertEqual(r.status_code,200,r.text)
            call.assert_not_called()
        return r.json()

    def test_price_spellings(self):
        for q in ['b9adach','bkadach','b9addech','9adah flous','b9adah']:
            with self.subTest(q=q):
                d=self.nlu(q)
                self.assertEqual(d['intent'],'information')
                self.assertIsNone(d['budget_dt'])
                self.assertIsNone(d['online'])
                self.assertEqual(d['normalized_message'],'Quel est le tarif de la formation ?')

    def test_all_institutions(self):
        for name in ['IIT','ISB','ISA','2I2S','2 i 2 s']:
            with self.subTest(name=name):
                d=self.nlu('b9adach fi '+name)
                self.assertIn(name.replace(' ','').upper(),d['normalized_message'])

    def test_periods(self):
        for q,period in [('l3am b9adah','annuel'),('chhar bkadah','mensuel'),('b9adach par an','annuel')]:
            with self.subTest(q=q): self.assertIn(period,self.nlu(q)['normalized_message'])

    def test_history_institution(self):
        for name in ['ISA','2I2S','IIT','ISB']:
            with self.subTest(name=name):
                self.assertIn(name,self.nlu('b9adach',[{'role':'user','content':'Nheb na9ra fi '+name}])['normalized_message'])

    def test_ambiguous_institution(self):
        self.assertEqual(self.nlu('b9adach',[{'role':'user','content':'ISA ou IIT ?'}])['normalized_message'],'Quel est le tarif de la formation ?')

    def test_explicit_school_overrides_history(self):
        self.assertIn('2I2S',self.nlu('b9adach 2I2S',[{'role':'user','content':'ISA'}])['normalized_message'])

    def test_ambiguous_short_messages(self):
        for q in ['9adah','ey','oui','nn','non']:
            with self.subTest(q=q): self.assertEqual(self.nlu(q)['intent'],'unclear')

    def test_price_in_context(self):
        d=self.gen('bkadach','Les frais de formation sont de 5200 DT.')
        self.assertEqual(d['facts']['fee_dt'],5200)
        self.assertIsNone(d['fee_period'])

    def test_explicit_annual_fee(self):
        d=self.gen('l3am b9adah ISA','ISA : Les frais annuels sont de 5200 DT.')
        self.assertEqual(d['facts']['fee_dt'],5200)
        self.assertEqual(d['fee_period'],'year')
        self.assertIn('fel 3am',d['response'])

    def test_explicit_monthly_fee(self):
        d=self.gen('chhar bkadah 2I2S','2I2S : Les frais sont de 600 DT par mois.')
        self.assertEqual(d['facts']['fee_dt'],600)
        self.assertEqual(d['fee_period'],'month')

    def test_missing_period_no_conversion(self):
        for ctx in ['Les frais sont de 5200 DT.','Les frais annuels sont de 5200 DT.','Les frais sont de 778 DT pour 9 mois.']:
            with self.subTest(ctx=ctx): self.assertIsNone(self.gen('chhar bkadah',ctx)['facts']['fee_dt'])

    def test_wrong_school(self):
        self.assertIsNone(self.gen('b9adach ISA','IIT : Les frais sont de 5200 DT.')['facts']['fee_dt'])

    def test_unsupported_currency_and_conflicts(self):
        for ctx in ['Les frais sont de 234 EUR.','Les frais annuels sont de 5200 DT par mois.','Les frais sont de 5200 DT ou 6000 DT.']:
            with self.subTest(ctx=ctx): self.assertIsNone(self.gen('b9adach',ctx)['facts']['fee_dt'])

    def test_normalized_question_generation(self):
        d=self.gen('Quel est le tarif mensuel de la formation à 2I2S ?', '2I2S : Les frais mensuels sont de 600 DT.', 'fr')
        self.assertEqual(d['fee_period'],'month')
        self.assertEqual(d['facts']['fee_dt'],600)

    def test_budget_not_rewritten(self):
        self.assertIsNone(api.fee_question('Nheb formation a ISA budget 4000 DT'))
        self.assertIsNone(api.fee_question('9addech men 3am'))

    def test_duration_spellings(self):
        for q in ['9adah men 3am','9adech men snin','9addech men sna','kadach men 3am','todom 9adah','9adah todom']:
            with self.subTest(q=q):
                d=self.nlu(q)
                self.assertEqual(d['intent'],'information')
                self.assertIsNone(d['budget_dt'])
                self.assertIsNone(d['online'])
                self.assertEqual(d['normalized_message'],'Quelle est la durée de la formation ?')

    def test_duration_school_and_history(self):
        for school in ['IIT','ISB','ISA','2I2S']:
            with self.subTest(school=school):
                self.assertIn(school,self.nlu('9adah men 3am '+school)['normalized_message'])
                self.assertIn(school,self.nlu('9adah men 3am',[{'role':'user','content':'Nheb na9ra fi '+school}])['normalized_message'])
        self.assertEqual(self.nlu('9adah men 3am',[{'role':'user','content':'IIT ou ISA'}])['normalized_message'],'Quelle est la durée de la formation ?')

    def test_duration_generation(self):
        d=self.gen('9adah men 3am','La formation dure trois ans.')
        self.assertEqual(d['academic_intent'],'duree')
        self.assertEqual(d['facts']['duration_years'],3)
        self.assertIn('3 snin',d['response'])
        for school in ['IIT','ISB','ISA','2I2S']:
            with self.subTest(school=school):
                d=self.gen('9adah men 3am '+school,school+' : La formation dure trois ans.')
                self.assertEqual(d['facts']['duration_years'],3)

    def test_duration_abstention(self):
        for ctx in ['Les frais annuels sont de 3100 DT.', 'La formation dure 3 ou 4 ans.', 'La formation dure trois ans. Le programme dure quatre ans.', 'La formation dure six mois.']:
            with self.subTest(ctx=ctx):
                self.assertIsNone(self.gen('9adah men 3am',ctx)['facts']['duration_years'])
        self.assertIsNone(self.gen('9adah men 3am ISA','IIT : La formation dure trois ans.')['facts']['duration_years'])

    def test_price_duration_separation(self):
        for q in ['l3am b9adah','chhar bkadah','b9adach IIT','Nheb na9ra 3am budget 4000 DT','9adah']:
            with self.subTest(q=q): self.assertIsNone(api.duration_question(q))
        self.assertIsNone(api.fee_question('9adah men 3am'))

class ConsolidationTests(unittest.TestCase):
    def setUp(self): self.client = TestClient(api.app)
    def nlu(self, q, history=None, lang='arabizi', raw=None):
        with patch.object(api.v4,'call', side_effect=AssertionError('No model expected') if raw is None else None, return_value=raw):
            r=self.client.post('/understand',json={'message':q,'language':lang,'history':history or []})
        self.assertEqual(r.status_code,200,r.text)
        return r.json()
    def test_short_topics(self):
        for q, word in [('win','Où'),('w les documents','documents'),('chourout','admission'),('date limite','date limite'),('les formations','formations'),('online?','mode')]:
            for school in ['IIT','ISB','ISA','2I2S']:
                with self.subTest(q=q,school=school):
                    d=self.nlu(q,[{'role':'user','content':'Nheb na9ra fi '+school}]); self.assertEqual(d['intent'],'information'); self.assertIn(word,d['normalized_message']); self.assertIn(school,d['normalized_message']); self.assertIsNone(d['online'])
    def test_switch_school(self):
        for old in ['l3am b9adah IIT','9adah men 3am IIT','win IIT']:
            for school in ['ISA','2I2S','ISB']:
                with self.subTest(old=old,school=school):
                    d=self.nlu('w '+school+'?',[{'role':'user','content':old}]); self.assertEqual(d['intent'],'information'); self.assertIn(school,d['normalized_message']); self.assertNotIn('IIT',d['normalized_message'])
    def test_unknown_school_switch(self): self.assertEqual(self.nlu('w ISA?')['intent'],'unclear')
    def test_explicit_budget(self): self.assertEqual(self.nlu('budget 4 000 DT')['budget_dt'],4000)
    def test_bare_amount_not_budget(self): self.assertIsNone(self.nlu('4000 DT')['budget_dt'])
    def test_greetings(self): self.assertEqual(self.nlu('aslema')['intent'],'unclear')
    def test_french_normalization(self):
        msg='Je cherche une formation en presentiel avec un budget de 4200 DT.'
        raw=dict(intent='orientation',budget_dt=4200,online=False,normalized_message='formation elementaire',language='fr')
        self.assertEqual(self.nlu(msg,lang='fr',raw=raw)['normalized_message'],msg)
    def test_unstated_budget(self):
        raw=dict(intent='information',budget_dt=3000,online=None,normalized_message='La formation coute 3000 DT ?',language='fr')
        self.assertIsNone(self.nlu('La formation coute 3000 DT ?',lang='fr',raw=raw)['budget_dt'])
    def test_invalid_output_fallback(self):
        with patch.object(api.v4,'call',side_effect=ValueError('Invalid JSON')):
            r=self.client.post('/understand',json={'message':'Nheb na9ra informatique','language':'arabizi'})
        self.assertEqual(r.status_code,200); self.assertEqual(r.json()['intent'],'unclear'); self.assertIsNone(r.json()['budget_dt'])
    def test_invalid_schema_fallback(self):
        self.assertEqual(self.nlu('Nheb na9ra informatique',raw={'intent':'invalid'})['intent'],'unclear')
    def test_complex_periodic_fee_abstains(self):
        with patch.object(api.v4,'call',side_effect=AssertionError('No model expected')):
            r=self.client.post('/generate',json={'question':'Chhar b9adah el licence informatique?', 'language':'arabizi','context':'Les frais annuels sont de 5200 DT.'})
        self.assertEqual(r.status_code,200); self.assertEqual(r.json()['status'],'unsupported_topic'); self.assertIsNone(r.json()['facts']['fee_dt'])
    def test_postpone_rule_before_inference(self): self.assertEqual(self.nlu('Najmou naakhrou rendez-vous mte3i?')['intent'],'reschedule')

if __name__ == '__main__': unittest.main()
