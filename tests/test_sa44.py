import unittest, io, hashlib, tempfile
from pathlib import Path
from ai.extraction.service import extract,read_blob
from ai.extraction.cli import run
class ExtractionTests(unittest.TestCase):
    def test_html(self):
        b,w=extract(b'<nav>Menu</nav><main><h1>Admission</h1><table><tr><th>Course</th><th>Hours</th></tr><tr><td>Math</td><td>60</td></tr></table></main>','html')
        self.assertEqual(b[0]['text'],'Admission'); self.assertEqual(b[1]['rows'][1],['Math','60']); self.assertNotIn('Menu',str(b))
    def test_md_txt(self):
        b,_=extract(b'# Admission\n\nConditions','md'); self.assertEqual(b[0]['kind'],'heading'); self.assertEqual(extract(b'Hello','txt')[0][0]['text'],'Hello')
    def test_pdf(self):
        import fitz
        d=fitz.open(); d.new_page().insert_text((50,50),'Admission'); d.new_page(); b,w=extract(d.tobytes(),'pdf'); d.close()
        self.assertEqual(b[0]['page'],1); self.assertIn(dict(code='NO_TEXT_OCR_REVIEW',page=2),w)
    def test_docx(self):
        from docx import Document
        d=Document(); d.add_heading('Programme',1); t=d.add_table(rows=1,cols=2); t.cell(0,0).text='Math'; t.cell(0,1).text='60'; f=io.BytesIO(); d.save(f)
        b,_=extract(f.getvalue(),'docx'); self.assertEqual(b[1]['rows'],[['Math','60']])
    def test_integrity(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'blob'; p.write_bytes(b'hello'); h=hashlib.sha256(b'hello').hexdigest(); self.assertEqual(read_blob(d,'blob',h,5),b'hello')
            with self.assertRaises(ValueError): read_blob(d,'blob','0'*64,5)
            r=run([dict(version_id=1,sha256=h,storage_path='blob',file_size=5,file_format='txt')],d,Path(d)/'out'); self.assertEqual(r['blocks'],1); self.assertFalse(r['rag_publication'])
