import argparse, json, os, tempfile, hashlib
from pathlib import Path
from .service import extract, read_blob, VERSION

QUERY = '''SELECT d.document_id,d.document_key,d.institution_key,d.document_type,d.title,d.source_url,
 v.version_id,v.version_number,v.sha256,v.language,v.academic_year,v.verification_status,
 b.storage_path,b.file_format,b.file_size
 FROM smartcampus_ai.documents d JOIN smartcampus_ai.document_versions v USING(document_id)
 JOIN smartcampus_ai.document_blobs b USING(sha256)
 WHERE d.document_type <> 'TEST' AND v.status='STORED'
 AND v.version_number=(SELECT max(w.version_number) FROM smartcampus_ai.document_versions w WHERE w.document_id=d.document_id)
 ORDER BY d.document_id'''

def write_jsonl(path, rows):
    path=Path(path)
    with tempfile.NamedTemporaryFile(mode='w',encoding='utf-8',dir=path.parent,delete=False) as f:
        tmp=f.name
        for row in rows: f.write(json.dumps(row,ensure_ascii=False)+'\n')
    os.replace(tmp,path)

def run(rows, blobroot, out, *, enable_ocr=False):
    version = 'sa44-v2-ocr' if enable_ocr else VERSION
    out=Path(out); out.mkdir(parents=True,exist_ok=True)
    manifests=[]; allblocks=[]; counts={}
    for row in rows:
        meta=dict(row); status='FAILED'; warnings=[]; blocks=[]
        try:
            data=read_blob(blobroot,meta['storage_path'],meta['sha256'],meta['file_size'])
            blocks,warnings=extract(data,meta['file_format'],enable_ocr=enable_ocr)
            status='EXTRACTED_WITH_WARNINGS' if blocks and warnings else 'EXTRACTED' if blocks else 'NO_TEXT'
        except Exception as e: warnings=[dict(code='EXTRACTION_FAILED',detail=str(e))]
        provenance={k:v for k,v in meta.items() if k!='storage_path'}
        for b in blocks:
            key=f"{meta['version_id']}:{meta['sha256']}:{version}:{b['block_number']}"
            allblocks.append(dict(**provenance,**b,block_id=hashlib.sha256(key.encode()).hexdigest(),extractor_version=version,rag_eligible=False))
        manifests.append(dict(**provenance,status=status,block_count=len(blocks),warnings=warnings,extractor_version=version,rag_eligible=False))
        counts[status]=counts.get(status,0)+1
    write_jsonl(out/'blocks.jsonl',allblocks); write_jsonl(out/'manifest.jsonl',manifests)
    report=dict(documents=len(manifests),blocks=len(allblocks),by_status=counts,tables=sum(b['kind']=='table' for b in allblocks),ocr_review_pages=sum(w['code']=='NO_TEXT_OCR_REVIEW' for m in manifests for w in m['warnings']),rag_publication=False)
    (out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    return report

def main():
    import psycopg
    from psycopg.rows import dict_row
    from config.settings import ROOT,DB_CONFIG
    p=argparse.ArgumentParser(); p.add_argument('--limit',type=int); p.add_argument('--ocr', action='store_true'); a=p.parse_args()
    if a.limit is not None and a.limit<1: p.error('--limit must be positive')
    with psycopg.connect(**DB_CONFIG,row_factory=dict_row) as conn: rows=conn.execute(QUERY).fetchall()
    root=Path(ROOT); out=root/'data/extracted'/(
        ('sa44_ocr_sample' if a.limit else 'sa44_v2_ocr')
        if a.ocr else
        ('sa44_sample' if a.limit else 'sa44_v1')
    )
    print(json.dumps(run(rows[:a.limit],root/'data/document_store/blobs',out,enable_ocr=a.ocr),ensure_ascii=False,indent=2))
if __name__=='__main__': main()
