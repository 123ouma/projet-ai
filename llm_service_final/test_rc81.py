import unittest
from unittest.mock import patch
from fastapi.testclient import TestClient
import api
import guardrails as guard

class RC81Tests(unittest.TestCase):
    def setUp(self): self.client=TestClient(api.app)
    def test_admission_evidence(self):
        for c, value in [('Le campus est ouvert.',None),('Une copie de CIN est obligatoire.',True),('Une copie de CIN n’est pas obligatoire.',False),('Une copie de CIN est obligatoire. Une copie de CIN est facultative.',None)]:
            with self.subTest(c=c), patch.object(api.v4,'call',side_effect=AssertionError('No inference')):
                r=self.client.post('/generate',json=dict(question='Copie de CIN lezemni?',context=c,language='arabizi'))
                self.assertEqual(r.status_code,200,r.text)
                d=r.json();self.assertEqual(d['academic_intent'],'admission');self.assertIs(d['facts']['cin_copy_required'],value)
                if value is None: self.assertIn('CIN',d['response'])
    def test_admission_bac(self):
        with patch.object(api.v4,'call',side_effect=AssertionError('No inference')):
            r=self.client.post('/generate',json=dict(question='Le bac obligatoire bech na9ra?',context='Le baccalauréat est obligatoire.',language='arabizi'))
        self.assertIs(r.json()['facts']['bac_required'],True)
    def test_compound_admission_not_forced(self):
        self.assertIsNone(guard.simple_admission_field('Copie de CIN lezemni et combien de frais?'))
    def test_schedule(self):
        for question, day in [('Tnajmou t9oulouli fama 9raya nhar sebt?','samedi'),('Famma cours nhar jom3a?','vendredi')]:
            with patch.object(api.v4,'call',side_effect=AssertionError('No inference')):
                r=self.client.post('/understand',json=dict(message=question,language='arabizi'))
            d=r.json();self.assertEqual(d['intent'],'information');self.assertIn(day,d['normalized_message']);self.assertIsNone(d['budget_dt'])
    def test_schedule_not_forced(self):
        for q in ['Fama 9raya nhar sebt fi IIT?', 'Fama 9raya nhar sebt? Nheb netsajjel.','Fama 9raya nhar sebt ken online?']:
            self.assertIsNone(guard.simple_schedule_question(q))
    def test_translation(self):
        q='I pay 1200 DT in rent. Which program would you recommend?'
        raw=dict(intent='orientation',budget_dt=1200,online=None,normalized_message='I pay 1200 DT en location. Quelle formation vous recommande ?',language='en')
        with patch.object(api.v4,'call',return_value=raw),patch.object(api,'french_retry',return_value='Je paie 1200 DT de loyer. Quelle formation me recommandez-vous ?') as retry:
            r=self.client.post('/understand',json=dict(message=q,language='en'))
        retry.assert_called_once_with(q);self.assertIsNone(r.json()['budget_dt']);self.assertTrue(r.json()['normalized_message'].startswith('Je paie'))
    def test_translation_fallback(self):
        q='I pay 1200 DT in rent. Which program would you recommend?'
        raw=dict(intent='orientation',budget_dt=None,online=None,normalized_message=q,language='en')
        for translated in ['I pay 1200 DT de loyer.', 'Je paie 999 DT de loyer.', 'Je paie un loyer.']:
            with patch.object(api.v4,'call',return_value=raw),patch.object(api,'french_retry',return_value=translated):
                r=self.client.post('/understand',json=dict(message=q,language='en'))
            self.assertEqual(r.json()['normalized_message'],q)
