"""Collecte des programmes ISB par semestre, au format attendu par run_pipeline.py.

    python collecte_isb.py --blobs blobs        # écrit blobs/ et inputs/isb_*_audit.csv

Pour chaque page publique : la page brute est gardée sous son SHA-256, et chaque matière est liée à son XPath
et à l'onglet « Semestre N » qui la contient. Rien n'est corrigé ni deviné : run_pipeline.py revérifie tout.
Les fichiers produits sont privés (voir .gitignore) : ne pas les publier sur GitHub.
"""
import argparse, csv, hashlib, json, re, time, urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
# formation_key de V4 -> page. `transport-et-logistique` (2e page de isb-transport) a le même programme : non reprise.
PAGES = {
    'isb-comptabilite': 'comptabilite',
    'isb-licence-droit-affaires': 'droit-des-affaires',
    'isb-finance': 'finance',
    'isb-ief': 'ingenierie-economique-et-financiere',
    'isb-droit': 'licence-nationale-en-droit',
    'isb-transport': 'licence-nationale-en-economie-de-transport-et-de-la-logistique',
    'isb-logistique-production': 'logistique-et-production',
    'isb-management': 'management',
    'isb-master-agroalimentaire': 'management-et-marketing-des-produits-agroalimentaires',
    'isb-marketing': 'marketing',
    'isb-master-distribution': 'marketing-distribution-et-relation-client',
    'isb-rh': 'ressources-humaines',
    'isb-business-economics': 'business-economics-2',
}
COLONNES = ['formation_key', 'semester', 'course_name', 'source_sha256', 'xpath', 'panel_id', 'source_url', 'source_id', 'status']


def norm(s): return ' '.join(str(s or '').split())


def matieres(raw, formation, url):
    """Une ligne par matière. ValueError si un onglet « Semestre N » n'a pas un panneau unique qui lui répond."""
    from lxml import html
    doc = html.fromstring(raw.decode('utf8')); arbre = doc.getroottree(); h = hashlib.sha256(raw).hexdigest()
    rows, vus = [], set()
    for tab in doc.xpath('//*[@role="tab"]'):
        m = re.fullmatch(r'semestre\s+(\d+)', norm(tab.text_content()), re.I)
        if not m: continue
        pid = tab.get('aria-controls'); panels = doc.xpath('//*[@role="tabpanel" and @id=$p]', p=pid)
        if len(panels) != 1 or panels[0].get('aria-labelledby') != tab.get('id'):
            raise ValueError(f'{formation} : onglet {norm(tab.text_content())} sans panneau unique')
        for li in panels[0].iter('li'):
            nom = norm(li.text_content()); cle = (m.group(1), nom.casefold())
            if not nom or li.find('.//li') is not None or cle in vus: continue
            vus.add(cle)
            rows.append(dict(formation_key=formation, semester=m.group(1), course_name=nom, source_sha256=h, xpath=arbre.getpath(li),
                             panel_id=pid, source_url=url, source_id=f'isb-web:{url.rsplit("/", 1)[-1]}', status='TO_VERIFY'))
    if not rows: raise ValueError(f'{formation} : aucune matière trouvée, la page a changé')
    return rows


def telecharger(url):
    req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0 (projet etudiant SmartCampus AI)'})
    with urllib.request.urlopen(req, timeout=30) as r: return r.read()


def collecter(blobs, inputs, lire=telecharger, pause=1.0):
    blobs, inputs = Path(blobs), Path(inputs); inputs.mkdir(parents=True, exist_ok=True)
    toutes, pages = {}, {}
    for k, slug in PAGES.items():
        url = f'https://isb.tn/{slug}'; raw = lire(url); toutes[k] = matieres(raw, k, url)
        h = hashlib.sha256(raw).hexdigest(); (blobs/h[:2]).mkdir(parents=True, exist_ok=True); (blobs/h[:2]/h).write_bytes(raw)
        pages[k] = dict(url=url, sha256=h, semesters=len({r['semester'] for r in toutes[k]}), rows=len(toutes[k])); time.sleep(pause)
    # On n'écrit les CSV qu'une fois toutes les pages lues : pas de mélange entre deux collectes.
    for ancien in inputs.glob('isb_*_audit.csv'): ancien.unlink()
    for k, rows in toutes.items():
        with (inputs/f'isb_{k[4:].replace("-", "_")}_audit.csv').open('w', encoding='utf-8-sig', newline='') as f:
            w = csv.DictWriter(f, COLONNES, delimiter=';'); w.writeheader(); w.writerows(rows)
    rapport = dict(collected_at=datetime.now(timezone.utc).isoformat(timespec='seconds'), rows=sum(p['rows'] for p in pages.values()), pages=pages)
    (inputs/'collecte.json').write_text(json.dumps(rapport, ensure_ascii=False, indent=2), encoding='utf8')
    return rapport


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0]); ap.add_argument('--blobs', type=Path, default=ROOT/'blobs')
    print(json.dumps(collecter(ap.parse_args().blobs, ROOT/'inputs'), ensure_ascii=False, indent=2))
