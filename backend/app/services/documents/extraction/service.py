"""SA-44 baseline: evidence-preserving extraction, never automatic RAG approval."""
import hashlib, io, re
from pathlib import Path

VERSION = 'sa44-v5-candidate'

def extract(data, fmt, *, enable_ocr=False):
    blocks, warnings = [], []
    def emit(kind, text='', page=None, **extra):
        text = text.strip()
        if text or extra.get('rows'):
            blocks.append(dict(block_number=len(blocks)+1, kind=kind, text=text, page=page, **extra))
    def table(rows, page=None, **extra):
        rows = [[str(c or '').strip() for c in row] for row in rows]
        if any(any(row) for row in rows):
            emit('table', '\n'.join(' | '.join(row) for row in rows), page, rows=rows, **extra)
    if fmt == 'pdf':
        import pymupdf as fitz
        with fitz.open(stream=data, filetype='pdf') as doc:
            if doc.needs_pass: raise ValueError('ENCRYPTED_PDF')
            for page in doc:
                n = page.number+1
                text = page.get_text('text', sort=True).strip()
                if not text:
                    warnings.append(
                        dict(code='NO_TEXT_OCR_REVIEW', page=n)
                    )

                    if enable_ocr:
                        from .ocr import extract_page_ocr

                        try:
                            ocr_text = extract_page_ocr(page)

                            if ocr_text:
                                emit(
                                    'text',
                                    ocr_text,
                                    n,
                                    extraction_method='OCR_TESSERACT',
                                    review_required=True,
                                    ocr_dpi=250
                                )
                            else:
                                warnings.append(
                                    dict(code='OCR_EMPTY', page=n)
                                )

                        except Exception as e:
                            warnings.append(
                                dict(
                                    code='OCR_FAILED_REVIEW',
                                    page=n,
                                    detail=str(e)
                                )
                            )
                from .pdf_extraction import extract_native
                extract_native(page, emit, table, warnings, n)

    elif fmt == 'docx':
        from docx import Document
        from docx.text.paragraph import Paragraph
        from docx.table import Table
        doc = Document(io.BytesIO(data))
        for child in doc.element.body:
            if child.tag.endswith('}p'):
                p = Paragraph(child,doc); style=p.style.name if p.style else ''
                emit('heading' if style.startswith('Heading') else 'paragraph',p.text,style=style)
            elif child.tag.endswith('}tbl'):
                t=Table(child,doc); table([[c.text for c in row.cells] for row in t.rows])
    elif fmt in ('html','htm'):
        from bs4 import BeautifulSoup
        soup=BeautifulSoup(data,'html.parser')
        for tag in soup.select('script,style,noscript,header,footer,nav,aside,form,iframe'): tag.decompose()
        for tag in list(soup.select('[hidden]')):
            if tag.parent is not None and not (tag.get('role') == 'tabpanel' or tag.find_parent(attrs={'role':'tabpanel'}) or tag.select_one('[role="tabpanel"]')):
                tag.decompose()
        body=soup.select_one('main, [role="main"], article') or soup.body or soup
        for tag in body.find_all(['h1','h2','h3','h4','h5','h6','p','li','table']):
            if tag.name=='table':
                if tag.find_parent('table'): continue
                table([[c.get_text(' ',strip=True) for c in tr.find_all(['th','td'],recursive=False)] for tr in tag.find_all('tr') if tr.find_parent('table') is tag]); continue
            if tag.find_parent(['table','p','li']): continue
            panel = tag.find_parent(attrs={'role':'tabpanel'})
            extra = {}
            if panel and panel.get('id'):
                links = body.find_all(attrs={'role':'tab','aria-controls':panel['id']})
                if len(links) == 1 and panel.get('aria-labelledby') == links[0].get('id'):
                    extra = dict(panel_id=panel['id'], panel_label=links[0].get_text(' ',strip=True))
                    m = re.fullmatch(r'Semestre\s+(\d+)', extra['panel_label'], re.I)
                    if m: extra['semester_number'] = int(m.group(1))
                else: warnings.append(dict(code='HTML_PANEL_LINK_REVIEW', panel_id=panel['id']))
            emit('heading' if tag.name.startswith('h') else 'paragraph',tag.get_text(' ',strip=True), html_tag=tag.name, **extra)
        if not blocks: emit('text',body.get_text('\n',strip=True)); warnings.append(dict(code='HTML_FALLBACK_REVIEW'))
    elif fmt in ('md','txt'):
        text=data.decode('utf-8-sig'); buf=[]
        def flush():
            emit('paragraph','\n'.join(buf)); buf.clear()
        for line in text.splitlines():
            if fmt=='md' and re.match(r'^#{1,6}\s',line): flush(); emit('heading',line.lstrip('#').strip())
            elif not line.strip(): flush()
            else: buf.append(line)
        flush()
    else: raise ValueError('UNSUPPORTED_FORMAT')
    if not blocks: warnings.append(dict(code='EMPTY_EXTRACTION'))
    return blocks,warnings

def read_blob(root, relative, sha, size):
    root=Path(root).resolve(); path=(root/relative).resolve()
    if not path.is_relative_to(root): raise ValueError('UNSAFE_PATH')
    if path.stat().st_size != size or size > 50*1024*1024: raise ValueError('SIZE_MISMATCH')
    data=path.read_bytes()
    if hashlib.sha256(data).hexdigest()!=sha: raise ValueError('SHA256_MISMATCH')
    return data
