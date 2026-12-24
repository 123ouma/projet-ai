"""Conservative native-text deduplication: geometry AND extracted cell evidence."""
import unicodedata
from collections import Counter

def norm(s):
    return ' '.join(unicodedata.normalize('NFC', str(s)).split())

def extract_native(page, emit, table, warnings, n):
    import pymupdf as fitz
    found = []
    try:
        for t in page.find_tables().tables:
            rows = t.extract()
            if rows and any(norm(c or '') for row in rows for c in row):
                cells = Counter(norm(c) for row in rows for c in row if norm(c or ''))
                found.append((fitz.Rect(t.bbox), rows, cells))
    except Exception:
        warnings.append(dict(code='TABLE_EXTRACTION_REVIEW', page=n))
        found = []
    if not found:
        for b in page.get_text('blocks', sort=True):
            if b[6] == 0: emit('text', b[4], n, bbox=list(b[:4]))
        return
    for block in page.get_text('dict', sort=True)['blocks']:
        if block.get('type') != 0: continue
        for line in block.get('lines', []):
            text = ''.join(s['text'] for s in line.get('spans', []))
            r = fitz.Rect(line['bbox']); key = norm(text)
            matches = []
            for rect, rows, cells in found:
                # Tolerate font ascenders and imperfect table borders, never
                # suppress a line unless its entire text matches a cell.
                expanded = fitz.Rect(rect.x0-8, rect.y0-8, rect.x1+8, rect.y1+8)
                if key and cells[key] and r.get_area() and (r & expanded).get_area()/r.get_area() >= .5:
                    matches.append(cells)
            if len(matches) == 1:
                matches[0][key] -= 1
            else:
                emit('text', text, n, bbox=list(r))
                if any((r & rect).get_area() > 0 for rect, _, _ in found):
                    warnings.append(dict(code='TABLE_TEXT_OVERLAP_REVIEW', page=n))
    for rect, rows, _ in found:
        table(rows, n, bbox=list(rect))
