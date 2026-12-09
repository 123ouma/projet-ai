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
| SA-65 | Outils de consultation de l'agent (8 outils READ sur les API du catalogue, contrat ToolCall/ToolResult) (Souhaila) | `app/services/agent/tools/`, `app/api/v1/agent.py` |
| SA-26 | Mémoire temporaire des conversations : expiration après inactivité, fenêtre de contexte bornée pour le LLM, purge | `app/services/memory/`, `app/api/v1/conversations.py` |

## Démarrage

### Avec Docker (recommandé)
```bash
cd backend
cp .env.example .env          # puis changer POSTGRES_PASSWORD et ADMIN_API_TOKEN
docker compose up --build
docker compose exec backend python -m app.db.migrate --seed   # données de démo (facultatif)
```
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

## Outils de l'agent (SA-65)

Outils de **consultation** (type `READ`) que l'agent LangGraph (SA-61, Oumayma) peut appeler.
Ils réutilisent les API du catalogue (SA-20 / SA-21) et suivent le contrat SD ↔ OB
(proposition de contrats SD pour la réunion 2 : ToolDefinition → ToolCall → ToolResult).

| Outil | API utilisée |
|---|---|
| `list_etablissements` | `GET /etablissements` |
| `search_formations` | `GET /formations` (établissement, niveau, domaine, texte) |
| `get_formation` | `GET /formations/{id}` |
| `get_programme` | `GET /formations/{id}/programme` |
| `get_tarifs` | `GET /formations/{id}/tarifs` |
| `get_conditions` | `GET /formations/{id}/conditions` |
| `search_tarifs` | `GET /tarifs?budget_max=` (orientation par budget, SA-66) |
| `compare_formations` | `GET /formations/compare` |

Routes :
- `GET /api/v1/agent/tools` : descriptions et schémas d'entrée (JSON Schema) pour configurer l'agent (SA-67) ;
- `POST /api/v1/agent/tools/call` : `{"call_id", "tool", "arguments"}` → `{"call_id", "status", "data", "sources", "error"}`.

Statuts : `OK`, `NOT_FOUND`, `INVALID_ARGUMENTS`, `FORBIDDEN`, `NEEDS_CONFIRMATION`, `UNAVAILABLE`
(toujours HTTP 200 : l'agent lit le statut). Arguments validés avant l'appel (argument inconnu refusé).
Une donnée absente reste `null` ou une liste vide avec un message : aucun tarif, condition ou URL n'est inventé.
Depuis Python (LangGraph) : `get_tool_registry().execute(ToolCall(...))`.
Variable : `AGENT_CATALOG_API_URL` (défaut `http://127.0.0.1:8000/api/v1`).

## Migrations

Fichiers `database/migrations/NNN_nom.sql`, appliqués dans l'ordre et une seule fois
(table `schema_migrations`). Pour modifier le schéma : **ajouter** un nouveau fichier
(`004_...sql`), ne jamais modifier une migration déjà appliquée.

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
