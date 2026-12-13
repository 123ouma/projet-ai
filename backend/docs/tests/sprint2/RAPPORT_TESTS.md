# Rapport de tests — Sprint 2 « Services et IA » (Marwen)

Branche `feature/SA-41-46-48-49-50-53-documents-rag` · 13/12/2026 · tickets SA-41, SA-46, SA-48, SA-49, SA-50, SA-53

## 1. Tests automatisés (pytest)

`TEST_DATABASE_URL=... pytest -v` sur PostgreSQL 16 réel : **147 passed** (dont 49 nouveaux tests du sprint 2).

| Fichier | Ticket | Résultat |
|---|---|---|
| `tests/test_documents_storage.py`, `tests/test_documents_api.py` | SA-41 | 9 passed |
| `tests/test_vector_unit.py`, `tests/test_vector_index.py` | SA-46 | 17 passed |
| `tests/test_document_changes.py` | SA-48 | 3 passed |
| `tests/test_indexation.py` | SA-49 / SA-50 | 12 passed |
| `tests/test_vector_retriever.py` | SA-53 (+ `/rag/answer` de bout en bout avec un faux LLM) | 6 passed |
| tests existants (SA-20/21/26/36/37/54/55) | — | 100 passed |

Journal complet : [`pytest.txt`](pytest.txt) · capture : [`captures/tests_rapport.png`](captures/tests_rapport.png)

## 2. Test final de bout en bout sur le corpus réel d'Islem (SA-45.4)

Données : `SmartCampus_Hybrid_FAISS_V3` d'Islem — 281 sections de **51 pages réelles** des sites IIT (21), ISB (28) et ISA (2).
Chaque page est importée comme document officiel par `POST /documents`, puis tout passe par la chaîne réelle :
API (uvicorn) et worker d'indexation lancés **en processus séparés**, PostgreSQL et FAISS réels.

| | Étape | Détail |
|---|---|---|
| ✅ | SA-41 import de 51 documents réels via POST /documents | 51 documents ({'IIT': 21, 'ISA': 2, 'ISB': 28}) en 0.4 s |
| ✅ | SA-48/49 changements détectés et indexés par le worker | 51 traitements terminés, 250 passages, 250 vecteurs FAISS, 0.5 s |
| ✅ | SA-49 chaque document est « indexe » | Counter({'indexe': 51}) |
| ✅ | SA-46/50 cohérence PostgreSQL ↔ FAISS (--verifier) | passages_postgresql    250 ; vecteurs_faiss         250 ; vecteurs_manquants     0 ; vecteurs_en_trop       0 ; passages_orphelins     0 ; coherent               True |
| ✅ | SA-53 recherche sur 12 questions réelles (sans filtre) | formation correcte top-1 3/12, top-5 7/12 ; par langue (top-5) {'fr': '2/4', 'en': '2/4', 'arabizi': '3/4'} |
| ✅ | SA-53 recherche sur 12 questions réelles (avec filtre établissement) | formation correcte top-1 6/12, top-5 9/12 ; par langue (top-5) {'fr': '3/4', 'en': '3/4', 'arabizi': '3/4'} |
| ✅ | SA-53 filtre établissement respecté | aucun passage d'un autre établissement |
| ✅ | SA-53 temps de réponse de /rag/search | moyenne 9.1 ms, max 14.8 ms (24 requêtes) |
| ✅ | SA-50 document retiré -> exclu de la recherche | ISLEM-IIT-01 présent avant (1e), absent après retrait |
| ✅ | SA-50 republication -> de nouveau trouvé | ISLEM-IIT-01 rang 1 |
| ✅ | SA-46 brouillon et document interne jamais renvoyés | aucune fuite |
| ✅ | SA-41 fichier public téléchargeable, brouillon caché | publié: 200, brouillon: 404 |
| ✅ | SA-50 nouvelle version : passages v2 trouvés, v1 supprimés | top-1 ISLEM-IIT-01-v2-CH-0002 |
| ✅ | SA-48 historique du document | ajout → retrait → publication → nouvelle_version |
| ✅ | SA-50 fichier illisible -> traitement « echoue » avec message | ExtractionError: PDF illisible : Stream has ended unexpectedly |
| ✅ | SA-50 relance manuelle acceptée (même traitement, pas de copie) | statut en_attente |
| ✅ | Cohérence finale PostgreSQL ↔ FAISS | passages_postgresql    250 ; vecteurs_faiss         250 ; vecteurs_manquants     0 ; vecteurs_en_trop       0 ; passages_orphelins     0 ; coherent               True |

**17 / 17 étapes OK.**

## 3. Les 12 questions du benchmark d'Islem (fr / en / arabizi)

Recherche `POST /rag/search` (top-5, filtre établissement). « Passage pertinent » = un des passages annotés
pertinents par Islem se retrouve dans nos 5 résultats.

| # | Langue | Question | Bonne formation (top-5) | Passage pertinent (top-5) | Islem bge-m3 : passage pertinent (top-5) |
|---|---|---|---|---|---|
| 0 | fr | Quels sont les modules de la licence Big Data à IIT ? | oui | oui | oui |
| 1 | fr | Quels sont les débouchés en management à ISB ? | non | non | oui |
| 2 | fr | Quelles sont les conditions d'admission en génie informatique à IIT ? | oui | non | oui |
| 3 | fr | Quels sont les modules du programme architecture à ISA ? | oui | — | non |
| 4 | en | What courses are included in the Big Data degree at IIT? | oui | oui | oui |
| 5 | en | What are the career opportunities in management at ISB? | non | non | oui |
| 6 | en | What are the admission requirements for computer engineering at IIT? | oui | non | oui |
| 7 | en | What courses are included in the architecture program at ISA? | oui | — | non |
| 8 | arabizi | Chnouma les modules mta3 licence Big Data fi IIT ? | oui | oui | oui |
| 9 | arabizi | Chnoua najem nekhdem ba3d formation management fi ISB ? | oui | non | oui |
| 10 | arabizi | Chnouma les conditions bech na9ra genie informatique fi IIT ? | non | non | oui |
| 11 | arabizi | Chnouma les modules mta3 architecture fi ISA ? | oui | — | non |

| Résumé | Notre chaîne (embedding « hashing ») | Islem (bge-m3) |
|---|---|---|
| Bonne formation dans le top-5 | 9 / 12 | — |
| Passage pertinent dans le top-5 | 3 / 9 | 9 / 12 |

**Conclusion** : la chaîne SA-41 → SA-53 fonctionne de bout en bout sur des données réelles (import, détection,
indexation, filtres de sécurité, versions, erreurs, relances, recherche en ~10 ms). La **qualité sémantique**, elle,
dépend du modèle d'embedding : avec l'embedding de test « hashing » (simple recouvrement de mots), la pertinence
est faible (3/9), alors que bge-m3 trouve un passage pertinent pour 9 questions sur 12 dans le benchmark d'Islem.
→ En production : `EMBEDDING_PROVIDER=sentence_transformers` + `EMBEDDING_MODEL=BAAI/bge-m3` (exactement le modèle
d'Islem) ou `EMBEDDING_PROVIDER=ollama` + `EMBEDDING_MODEL=bge-m3`.

## 4. Captures des API (Swagger)

| Ticket | Capture |
|---|---|
| SA-41 | [Ajout d'un document PDF (201)](captures/sa41_1_post_document.png) · [Document réel avec 2 versions](captures/sa41_2_get_document.png) |
| SA-46 | [État de la base vectorielle FAISS](captures/sa46_indexation_etat.png) |
| SA-48 | [Historique des changements](captures/sa48_historique.png) |
| SA-49 | [État d'indexation d'un document](captures/sa49_indexation_document.png) · [Traitements du worker](captures/sa49_jobs.png) |
| SA-50 | [Traitement échoué avec son erreur](captures/sa50_1_jobs_echoue.png) · [Relance manuelle](captures/sa50_2_relancer.png) |
| SA-53 | [Recherche, question en français](captures/sa53_1_rag_search_fr.png) · [Recherche, question en arabizi](captures/sa53_2_rag_search_arabizi.png) |

## 5. Limites et points à suivre

- **Modèle d'embedding** : Hugging Face n'était pas accessible dans l'environnement de test ; bge-m3 n'a donc pas
  été exécuté ici (seul le client Ollama est testé avec un faux serveur). À valider sur une machine de l'équipe.
- **LLM** : `/rag/answer` est testé avec un faux LLM (le service d'Oumayma n'était pas lancé).
- **Corpus d'Islem** : marqué expérimental (`rag_publication: false`) ; il a été importé uniquement dans une base
  de test. À ne publier qu'après sa validation.
- **Performance** : bge-m3 sur CPU encode ~1,6 passage/s (mesure d'Islem) ; c'est le worker qui s'en charge en
  arrière-plan, la recherche n'encode que la question.
- Swagger pré-remplit les champs facultatifs (`formation_id=0`, `source_url=string`) : les vider avant d'envoyer,
  sinon l'API répond 422 (validation normale).
