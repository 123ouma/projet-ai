# SmartCampus V5 — candidat expérimental privé

Extraire dans un NOUVEAU dossier. Ne pas écraser V4 ni publier sur GitHub.
Depuis Git Bash dans ce dossier :

```bash
python -m pip install -r requirements.txt
python collecte_isb.py --blobs blobs        # facultatif : relit les 13 pages publiques d'isb.tn
python run_pipeline.py --blobs blobs
```

Mettre `SmartCampus_Hybrid_V4_Corpus.zip` dans `inputs/`. Les dossiers `inputs/`, `blobs/` et `outputs/` sont privés et ignorés par Git.

## Corrections (Marwen, 25/12/2026)
- Le pipeline s'arrêtait au démarrage : `pytest` était lancé dans ce dossier, où il n'y a pas de tests (code 5). Il lance maintenant ceux de la racine du dépôt.
- `collecte_isb.py` remplace les CSV et les blobs non transmis. La collecte du 25/12/2026 donne 624 matières (619 dans la première), avec les mêmes contrôles.
- Les fragments réduits à un titre ou à une lettre sont écartés après la vérification de reconstruction, et gardés dans `excluded_children.jsonl`.
- Quarantaine confirmée sur le site : la page « Licence nationale en droit » affiche des matières d'économie (47 matières sur 54 communes avec Business Economics) et la page « Économie de transport » a exactement le programme de Business Economics. L'erreur est sur isb.tn : c'est à l'école de dire quel programme est le bon.

Le pipeline lance les tests puis vérifie les lignes CSV contre les blobs HTML locaux (SHA-256, XPath, lien onglet/panneau, texte). Le chemin par défaut correspond au dossier Sprint1 connu. Si différent : `python run_pipeline.py --blobs "CHEMIN/data/document_store/blobs"`. Le modèle MiniLM doit être disponible localement ou téléchargé au premier lancement. CPU par défaut. `--tests-only` ne nécessite pas les blobs ni le modèle ; `--no-embeddings` produit uniquement le corpus.

Les résultats privés sont dans outputs/v5_DATE_HEURE. Aucun accès SQL, aucune publication automatique. Ne pas lancer Python avec -O (les assertions sont des barrières de contrôle).

## Changements et limites
- PDF : détection préalable, suppression uniquement d'une ligne entière correspondant à une cellule extraite et à une zone proche du tableau ; multiplicité limitée. En cas d'ambiguïté, conservation et avertissement. Les tests synthétiques passent sur PyMuPDF 1.26.7. Les vrais PDF ne sont pas inclus : la déduplication des anciens fragments PDF V4 n'est pas garantie et ils ne sont pas réextraits par ce pipeline.
- HTML : métadonnées de panneau et semestre, conservation des panneaux masqués. Les anciens programmes ISB concernés sont remplacés par des preuves CSV vérifiées directement dans les blobs, pas par une nouvelle collecte.
- Quarantaine prudente : IEF, Transport et isb-droit ; programme Business Economics également isolé à cause de la duplication. Les sections hors programme Droit des Affaires sont isolées par précaution. Aucun transfert de matières entre formations. Les exclusions sont conservées pour revue.
- Les titres parents identiques à leur titre de section sont exclus. Les enfants de parents conservés restent intacts pour garantir la reconstruction.
- Les nouveaux fragments utilisent la provenance XPath et SHA-256, sans inventer de source_block_ids ni de version SA-42. Marwen doit adapter la validation de provenance pour accepter ce schéma avant toute intégration. Les fragments restent TO_VERIFY, rag_eligible=false.
- Le notebook V4 de référence reste inchangé. Le pipeline Python est la nouvelle procédure reproductible ; aucun nouveau notebook exécuté n'est fourni.
- Les tests locaux sont exécutés ; la génération réelle V5 et les embeddings ne sont pas exécutés ici (blobs et modèle absents). Les métriques finales seront calculées sur votre PC. Validation académique, confidentialité, benchmark de Marwen et réextraction des PDF réels restent nécessaires.
