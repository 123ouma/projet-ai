from app.services.documents.extraction.service import extract

def test_hidden_semester_panels():
    html = b'''<main><ul><li role="tab" id="s1" aria-controls="p1">Semestre 1</li><li role="tab" id="s2" aria-controls="p2">Semestre 2</li></ul><div role="tabpanel" id="p1" aria-labelledby="s1"><ul><li>Math</li></ul></div><div hidden role="tabpanel" id="p2" aria-labelledby="s2"><ul><li>Python</li></ul></div></main>'''
    blocks,_ = extract(html,'html')
    assert {b['text']:b['semester_number'] for b in blocks if 'semester_number' in b} == {'Math':1,'Python':2}
