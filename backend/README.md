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
| SA-26 | Mémoire temporaire des conversations : expiration après inactivité, fenêtre de contexte bornée pour le LLM, purge | `app/services/memory/`, `app/api/v1/conversations.py` |
| SA-28 | Comptes, authentification Argon2id/Bearer et rôles avec périmètre établissement | `app/api/v1/auth.py`, `app/core/security.py` |

## Démarrage

### Avec Docker (recommandé)
```bash
cd backend
cp .env.example .env          # puis changer POSTGRES_PASSWORD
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
pytest                                  # tests unitaires et API sur SQLite isolé
TEST_DATABASE_URL=... pytest tests/test_api.py  # intégration PostgreSQL facultative
```
Les tests API locaux remplacent `get_db` par une base SQLite en mémoire et ne lisent
ni n'écrivent dans une base de développement ou de production. `tests/test_api.py`
nécessite une base PostgreSQL de test séparée, migrée et seedée.

## Endpoints (préfixe `/api/v1`)

La consultation du catalogue reste publique. Les écritures de formations, programmes,
tarifs et conditions exigent un compte authentifié avec le rôle correspondant à
l'établissement concerné, ou le rôle `administrateur`. L'inscription publique attribue
uniquement le rôle `candidat`.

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
| POST | `/visitor-sessions` | SA-25 |
| GET / DELETE | `/visitor-sessions/{session_id}` | SA-25 |
| POST | `/visitor-sessions/{session_id}/claim` | SA-29 |
| POST | `/auth/register` | SA-28 |
| POST | `/auth/login` | SA-28 |
| GET | `/auth/me` | SA-28 |
| POST | `/auth/logout` | SA-28 |

Les routes SA-25 créent un UUID côté serveur et placent le secret d'accès dans un cookie
`HttpOnly`, `SameSite=Lax` (et `Secure` en production). Seul son hash SHA-256 est stocké.
Avant le rattachement, les routes de conversation vérifient la propriété par ce cookie.
Un utilisateur authentifié peut appeler `/visitor-sessions/{session_id}/claim` : le cookie
prouve la propriété initiale, puis le compte devient propriétaire de la session sans déplacer
ni effacer l'historique. Après le rattachement, l'accès aux conversations et à la session
requiert le Bearer du même compte; le cookie seul ne suffit plus. Le rattachement est
idempotent pour ce compte et refusé si la session appartient déjà à un autre compte.
La déconnexion révoque le Bearer sans délier la session, et une session terminée ou expirée
reste inaccessible. La durée d'inactivité se configure avec `VISITOR_SESSION_TTL_MINUTES`
(60 par défaut). Terminer une session efface aussi sa mémoire SA-26. Le worker
`python -m app.workers.purge_memory` purge périodiquement les sessions terminées ou expirées.

Les comptes utilisent Argon2id pour les mots de passe et des jetons Bearer opaques,
aléatoires et révocables; seul leur hash SHA-256 est stocké. Les jetons expirent après
`AUTH_TOKEN_TTL_MINUTES` (60 par défaut). Le rôle public par défaut est `candidat`;
les rôles responsables et administrateur doivent être attribués par une procédure
administrative. Les rôles responsables sont limités à leur établissement.

## Migrations

Fichiers `database/migrations/NNN_nom.sql`, appliqués dans l'ordre et une seule fois
(table `schema_migrations`). Pour modifier le schéma : **ajouter** un nouveau fichier
(`006_...sql` après SA-28), ne jamais modifier une migration déjà appliquée.

```bash
python -m app.db.migrate --status
```

## Points à coordonner avec l'équipe

- **Islem (SA-12 / SA-17)** : `002_catalogue.sql` crée les tables du catalogue pour débloquer
  SA-20/21. À fusionner avec votre modèle : une seule version des tables doit rester.
- **Islem (SA-18)** : `database/seeds/001_catalogue_demo.sql` contient des données **fictives** ;
  à remplacer par les données collectées.
- **Fares (SA-25 / SA-29)** : la mémoire conserve le même UUID de session avant et après
  rattachement au compte authentifié.
- **Souhaila (SA-36 / SA-37)** : utiliser `memory.context_for_llm(session_id)` pour l'historique
  envoyé au LLM (voir `services/memory/__init__.py`).
- **Worker** : lancer `python -m app.workers.purge_memory` périodiquement.

## Connexion progressive et reprise du dialogue (SA-84)

Le candidat discute **sans compte** ; il peut se connecter **au milieu** de la conversation sans la perdre.

| Étape | Appel | Détail |
|---|---|---|
| Premier message | `POST /visitor-sessions` (SA-25) | session visiteur, jeton dans un cookie HttpOnly |
| Chaque message | `POST /assistant/chat/{session_id}` | **protégé** par `require_session_access` : cookie du visiteur avant liaison, jeton Bearer du compte après |
| Connexion proposée | front | après 2 réponses, ou tout de suite pour une préinscription / un rendez-vous ; jamais obligatoire |
| Connexion / compte | `POST /auth/login` · `/auth/register` (SA-28) | depuis le panneau du chat |
| Liaison | `POST /visitor-sessions/{id}/claim` (SA-29) | la conversation en cours appartient désormais au compte |
| Reprise (même navigateur) | `GET /visitor-sessions/{id}` puis `GET /conversations/{id}/messages` | identifiant gardé dans le navigateur |
| Reprise (autre appareil) | **`GET /visitor-sessions/mine`** (nouveau) | conversations actives du compte, la plus récente d'abord |

Une session expirée (410) ou inaccessible est remplacée par une nouvelle, et le message est renvoyé.
Limites : la reprise dépend des durées de vie existantes (`VISITOR_SESSION_TTL_MINUTES`,
`MEMORY_TTL_MINUTES`, `AUTH_TOKEN_TTL_MINUTES`) ; le jeton du compte est gardé dans le `localStorage`
du navigateur (à remplacer par un cookie HttpOnly en production).
