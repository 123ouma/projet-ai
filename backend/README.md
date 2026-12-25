# SmartCampus AI — Backend

Backend FastAPI + PostgreSQL du projet SmartCampus AI (orientation et préinscription NAU).
Structure conforme au document d'architecture SA-4 (§8).

## Tickets couverts dans cette contribution (Marwen)

| Ticket | Contenu | Fichiers principaux |
|---|---|---|
| SA-7  | Initialisation du backend : app FastAPI, config `.env`, CORS, `/health`, gestion des conflits (409), Dockerfile | `app/main.py`, `app/core/` |
| SA-16 | PostgreSQL : connexion SQLAlchemy, exécuteur de migrations SQL, docker-compose avec healthcheck | `app/core/database.py`, `app/db/migrate.py`, `database/migrations/001_init.sql`, `docker-compose.yml` |
| SA-20 | API des formations et des programmes (liste filtrée et paginée, détail, création, modification, archivage, programme par année/semestre) | `app/api/v1/formations.py` |
| SA-21 | API des tarifs et des conditions d'admission, consultation par budget, comparaison de 2 à 4 formations | `app/api/v1/admissions.py` |
| SA-36 | Connexion au service LLM d'Oumayma (Qwen3.5-9B, SA-34) : client HTTP, clé `X-API-Key`, gestion des erreurs 502/503, routes `/assistant` (Souhaila) | `app/services/llm/`, `app/api/v1/assistant.py` |
| SA-37 | Dialogue multi-tours : l'historique de la session (mémoire SA-26) est envoyé au LLM (champ `history`), profil cumulé (budget, en ligne) — route `/assistant/chat/{session_id}` (Souhaila) | `app/services/llm/conversation.py`, `app/api/v1/assistant.py` |
| SA-54 / SA-55 | Passages → LLM (contexte sourcé, limite 2 500 car.) et `POST /rag/answer` avec sources ; recherche simulée en attendant SA-53 (Souhaila) | `app/services/rag/`, `app/api/v1/rag.py` |
| SA-26 | Mémoire temporaire des conversations : expiration après inactivité, fenêtre de contexte bornée pour le LLM, purge | `app/services/memory/`, `app/api/v1/conversations.py` |
| SA-41 | API de gestion des documents officiels : ajout (PDF/TXT/MD), consultation, modification, nouvelle version, publication, retrait, suppression | `app/api/v1/documents.py`, `app/services/documents/`, `004_documents.sql` |
| SA-46 | Base de données vectorielle **FAISS** : passages + embeddings dans PostgreSQL, index FAISS sur disque, documents de test | `app/services/vector/`, `005_document_chunks.sql`, `app/scripts/documents_test.py` |
| SA-48 | Détection des changements des documents : trigger PostgreSQL → table `document_changes` | `006_document_changes.sql`, `GET /documents/{id}/historique` |
| SA-49 | Worker d'indexation : extraction → découpage → embeddings → FAISS, statut de chaque traitement | `app/services/indexing.py`, `app/workers/indexer.py`, `007_indexation_jobs.sql` |
| SA-50 | Modifications, suppressions et erreurs : remplacement / suppression des passages, relances automatiques et manuelles sans doublon | `app/services/indexing.py`, `app/api/v1/indexation.py` |
| SA-53 | Recherche sémantique dans FAISS (contrat 6.4), branchée au RAG de SA-54/55 | `app/services/rag/vector_retriever.py`, `POST /rag/search` |

## Démarrage

### Avec Docker (recommandé)
```bash
cd backend
cp .env.example .env          # puis changer POSTGRES_PASSWORD et ADMIN_API_TOKEN
docker compose up --build
docker compose exec backend python -m app.db.migrate --seed   # données de démo (facultatif)
docker compose exec worker python -m app.scripts.documents_test  # documents de test indexés (facultatif)
```
Trois services : `db` (PostgreSQL), `backend` (API) et `worker` (indexation FAISS, SA-49).
Documentation interactive : http://localhost:8000/docs

### Sans Docker
```bash
cd backend
python -m venv .venv && source .venv/bin/activate   # Windows : .venv\Scripts\activate
pip install -r requirements-dev.txt
cp .env.example .env           # adapter DATABASE_URL
python -m app.db.migrate --seed
uvicorn app.main:app --reload
```

### Tests
```bash
cd backend
pytest                                  # tests unitaires (sans base)
TEST_DATABASE_URL=... pytest            # + tests d'intégration API sur une base de test
```

## Endpoints (préfixe `/api/v1`)

Consultation publique ; les routes d'écriture exigent l'en-tête `X-Admin-Token`
(**provisoire**, remplacé par le rôle « responsable NAU » de SA-28).

| Méthode | Route | Ticket |
|---|---|---|
| GET | `/etablissements` | SA-20 |
| GET | `/formations?etablissement=&niveau=&domaine=&q=&limit=&offset=` | SA-20 |
| GET | `/formations/{id}` (avec programme) | SA-20 |
| POST / PATCH / DELETE* | `/formations`, `/formations/{id}` (*archivage) | SA-20 |
| GET / PUT | `/formations/{id}/programme` | SA-20 |
| GET | `/tarifs?annee=&etablissement=&niveau=&budget_max=` | SA-21 |
| GET | `/formations/{id}/tarifs?annee=` | SA-21 |
| PUT / DELETE | `/formations/{id}/tarifs/{2026-2027}` | SA-21 |
| GET / PUT | `/formations/{id}/conditions` | SA-21 |
| GET | `/formations/compare?ids=1,3&annee=` | SA-21 |
| POST | `/conversations/{session_id}/messages` | SA-26 |
| GET | `/conversations/{session_id}/messages` (historique) | SA-26 |
| GET | `/conversations/{session_id}/context` (fenêtre pour le LLM) | SA-26 |
| DELETE | `/conversations/{session_id}` | SA-26 |
| POST | `/assistant/understand` (intent, budget_dt, online) | SA-36 |
| GET | `/assistant/health` (service LLM joignable ? mode mock ?) | SA-36 |
| POST | `/assistant/chat/{session_id}` (avec historique + profil cumulé) | SA-37 |
| GET / POST | `/documents` (liste filtrée ; ajout multipart avec `fichier`) | SA-41 |
| GET / PATCH / DELETE | `/documents/{id}` (suppression : brouillon ou retiré seulement) | SA-41 |
| POST | `/documents/{id}/versions` (nouveau fichier), `/documents/{id}/publier`, `/documents/{id}/retirer` | SA-41 |
| GET | `/documents/{id}/fichier?version=` (public si publié + public, sinon responsable) | SA-41 |
| GET | `/documents/{id}/historique` (journal des changements) | SA-48 |
| GET | `/indexation/etat`, `/indexation/jobs?statut=&document_id=`, `/documents/{id}/indexation` | SA-49 |
| POST | `/indexation/jobs/{id}/relancer`, `/indexation/relancer-echecs`, `/documents/{id}/reindexer` | SA-50 |
| POST | `/rag/search` (passages, contrat 6.4) | SA-53 |
| POST | `/rag/answer` (réponse avec sources) | SA-55 |

## Service LLM (SA-36)

Le backend appelle le service LLM **local** d'Oumayma (`llm_service_final/`, RC3 : Qwen2.5-1.5B
fine-tuné QLoRA, quantifié GGUF, servi par Ollama + FastAPI sur le port 8001) :

| Service LLM | Utilisé par |
|---|---|
| `GET /health` | `GET /api/v1/assistant/health` (`running` = prêt, `model_missing` = modèle absent) |
| `POST /understand` | `POST /api/v1/assistant/understand` et `/assistant/chat/{session_id}` |
| `POST /generate` | client prêt (`llm.generate(question, context, language)`) pour le RAG (SA-54) |

Variables dans `.env` :
```
LLM_API_URL=http://127.0.0.1:8001
LLM_API_KEY=                 # optionnelle : le service local n'exige pas de clé
LLM_TIMEOUT_SECONDS=120
```

Lancer le service LLM : voir `llm_service_final/README.md` (installer le modèle dans Ollama,
puis `python -m uvicorn api:app --host 127.0.0.1 --port 8001`).

Langues : `fr`, `en`, `arabizi` (fournies par le frontend). Message : 600 caractères max.
Erreurs : `503` si le service est injoignable ou pas prêt, `502` si la réponse est invalide ou si
l'inférence échoue. Le service ne gère pas la mémoire : l'historique est géré par le backend (SA-37).

## Historique des conversations (SA-37)

`POST /api/v1/assistant/chat/{session_id}` (session_id = UUID de la session visiteur) :
1. récupère les messages précédents avec `memory.context_for_llm(session_id)` (SA-26, 20 messages / 8000 caractères max) ;
2. les envoie au LLM dans le champ optionnel `history` : `[{"role": "user"|"assistant", "content": "..."}]` ;
3. enregistre le message de l'étudiant et la réponse du LLM (JSON intent/budget_dt/online) dans la mémoire ;
4. renvoie la compréhension du message + un **profil cumulé** : un budget donné au 1er message est conservé
   si le message suivant ne le répète pas.

Si le LLM échoue (502/503), rien n'est enregistré. `/assistant/understand` (SA-36, sans historique) reste inchangé :
sans historique, la requête envoyée au service LLM est identique à SA-36.
Le service LLM doit lire `history` pour en tenir compte (extension du service d'Oumayma) ; un service
qui ne le connaît pas l'ignore sans erreur.
Nouvelle conversation : `DELETE /api/v1/conversations/{session_id}`.

## RAG : réponse avec sources (SA-54 / SA-55)

`POST /api/v1/rag/answer` : `{"question", "language", "establishment_code"?, "formation_id"?}`

1. **Recherche** (SA-53, Marwen) → passages au format 6.4 du document V1, depuis la base
   vectorielle FAISS (`"retriever": "faiss"`). Le moteur **simulé** sur corpus fictif reste
   disponible avec `RAG_RETRIEVER=simulated` (`app/services/rag/data/corpus_test.json`).
2. **SA-54** (`app/services/rag/context.py`) : passages pertinents seulement (seuil + moitié du meilleur score,
   4 max, sans doublon), mis en forme avec leur provenance (`[Source n] — IIT — titre — p. 4-5`)
   dans la limite de 2 500 caractères de `/generate`.
3. **Génération** : `POST /generate` du service LLM (question + contexte + langue).
4. **SA-55** (`app/services/rag/service.py`) : réponse au format 6.5 complété :
   `status` (`ANSWERED` / `NO_RELIABLE_SOURCE`), `answer`, `sources` (document_id, chunk_id, title,
   establishment_code, source_url, pages), `needs_human_review`.

Sans passage pertinent, le LLM n'est pas appelé et la réponse invite à vérifier auprès de l'administration
(fr / en / arabizi). Même chose si `/generate` répond `missing_context` ou `unsupported_topic`.
Seuls les passages réellement transmis au LLM sont cités comme sources.

## Documents officiels et base vectorielle FAISS (SA-41 → SA-53)

```
responsable ──API SA-41──> documents + document_versions (PostgreSQL) + fichiers (DOCUMENTS_DIR)
                               │ trigger SA-48
                               ▼
                        document_changes ──worker SA-49/50──> extraction → passages → embeddings
                                                                  │
                         document_chunks (texte, pages, embedding) + index FAISS (VECTOR_INDEX_DIR)
                                                                  │
candidat ── /rag/answer ── SA-53 FaissRetriever ──────────────────┘ ── SA-54/55 ── réponse sourcée
```

- **Qui voit quoi** : seule la **version courante** des documents **publiés** et **publics** est cherchable.
  Brouillons, documents internes, retirés ou supprimés ne sortent jamais (filtre appliqué pendant la
  recherche FAISS) — vérifié par `python -m app.scripts.documents_test`.
- **FAISS** : `IndexIDMap2(IndexFlatIP)` sur vecteurs normalisés (similarité cosinus, recherche exacte).
  L'id d'un vecteur = l'id du passage dans `document_chunks`. PostgreSQL reste la référence :
  `python -m app.workers.indexer --rebuild` reconstruit l'index, `--verifier` contrôle la cohérence.
- **Embeddings** (`EMBEDDING_PROVIDER`) :
  - `ollama` (recommandé) : `ollama pull bge-m3` puis `EMBEDDING_MODEL=bge-m3` — multilingue fr/en/ar ;
  - `sentence_transformers` : `pip install sentence-transformers`, ex. `paraphrase-multilingual-MiniLM-L12-v2` ;
  - `hashing` : sans modèle, pour les tests uniquement (pas de vraie recherche sémantique).
  Changer de modèle → `python -m app.workers.indexer --reindexer-tout` (l'index refuse un modèle différent).
- **Worker** (`python -m app.workers.indexer`) : lit les changements, regroupe par document
  (un seul traitement en attente), indexe ou retire, statut `en_attente → en_cours → termine | echoue`.
  Erreur passagère (Ollama arrêté…) : nouvel essai automatique (3 max, délai doublé) ; sinon relance
  manuelle `POST /indexation/jobs/{id}/relancer`. Un traitement interrompu est repris au bout de 30 min.
- **Formats** : PDF et DOCX (extraction SA-44, tableaux compris), TXT, MD — 20 Mo max. Un PDF scanné est
  refusé : `python -m app.scripts.ocr_a_valider scan.pdf` produit un texte à relire, puis à déposer. Passages ~800 caractères,
  chevauchement 120, sans déborder d'une page (la page citée est exacte).

## Recherche avancée (SA-53)

`RAG_RETRIEVER` choisit le moteur ; `faiss` reste la valeur par défaut.

| Moteur | Passages | Recherche |
|---|---|---|
| `faiss` | documents publiés | dense seule |
| `avance` | documents publiés | dense + BM25 (RRF), Cross-Encoder, Top-10 → Top-3 |
| `corpus` | corpus hybride **validé** (SA-45) | idem, plus l'extrait du parent |

```bash
pip install -r requirements-rerank.txt                       # Cross-Encoder et MiniLM (PyTorch)
python -m app.scripts.index_corpus chemin/vers/corpus --controle     # vérifie la livraison, n'écrit rien
python -m app.scripts.index_corpus chemin/vers/corpus                # index servi par l'API
```

- L'index est refusé si un parent manque, si le mapping a un trou ou est décalé, ou si aucun passage n'est
  validé. Un index `--experimental` sert à l'évaluation ; l'API refuse de le charger.
- « semestre 3 » écarte les autres semestres, quand le corpus les indique (V5).
- « … à l'IIT ? » filtre sur l'IIT (`RAG_FILTRE_AUTO`) ; sans résultat, la recherche est refaite sans ce filtre.
- Si le Cross-Encoder ne se charge pas, la recherche continue sans reranking et l'erreur est dans les logs.
- `score` reste le cosinus (seuil de SA-54) ; `rerank_score` est la note du Cross-Encoder.
- `/generate` accepte 2 500 caractères : un parent entier (600 tokens) les remplirait. On envoie donc
  une fenêtre de 700 caractères autour du child, pour garder 3 sources.
- Évaluation : `experiments/SA-53/`.

## Migrations

Fichiers `database/migrations/NNN_nom.sql`, appliqués dans l'ordre et une seule fois
(table `schema_migrations`). Pour modifier le schéma : **ajouter** un nouveau fichier
(`008_...sql`), ne jamais modifier une migration déjà appliquée.

```bash
python -m app.db.migrate --status
```

## Points à coordonner avec l'équipe

- **Islem (SA-12 / SA-17)** : `002_catalogue.sql` crée les tables du catalogue pour débloquer
  SA-20/21. À fusionner avec votre modèle : une seule version des tables doit rester.
- **Islem (SA-18)** : `database/seeds/001_catalogue_demo.sql` contient des données **fictives** ;
  à remplacer par les données collectées.
- **Fares (SA-25 / SA-28 / SA-29)** : `session_id` de la mémoire = UUID de la session visiteur ;
  ajouter la clé étrangère et le contrôle de propriété. Remplacer `require_responsable`
  (`core/security.py`) par la vérification du rôle.
- **Souhaila (SA-36 / SA-37)** : utiliser `memory.context_for_llm(session_id)` pour l'historique
  envoyé au LLM (voir `services/memory/__init__.py`).
- **Worker** : lancer `python -m app.workers.purge_memory` périodiquement.
- **Choix d'embedding (SA-46)** : à valider en équipe (bge-m3 via Ollama proposé) ; calibrer
  `SCORE_MINIMUM` de `rag/context.py` (SA-54) avec ce modèle : les scores cosinus diffèrent de ceux
  du moteur simulé.
- **Fares (SA-28)** : les routes `/documents` et `/indexation` utilisent aussi `require_responsable`
  (jeton provisoire) : elles passeront au rôle « responsable NAU » avec le reste.
- **Souhaila (SA-54 / SA-55)** : `get_retriever()` renvoie maintenant `FaissRetriever` ; le contrat 6.4
  est inchangé (`chunk_id`, `document_id` = code du document, `title`, `source_url`, pages, score).
