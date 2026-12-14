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
| SA-65 | Outils de consultation de l'agent (8 outils READ sur les API du catalogue, contrat ToolCall/ToolResult) (Souhaila) | `app/services/agent/tools/`, `app/api/v1/agent.py` |
| SA-62 | Sélection et appel des outils par l'agent LangGraph (SA-61/SA-67, Oumayma) : filtres explicites du message, appel du ToolRegistry SA-65, réponse fr/en/arabizi écrite à partir des données, route `/agent/chat/{session_id}` (Souhaila) | `app/services/agent/tool_selector.py`, `app/services/agent/integration.py`, `app/api/v1/agent.py` |
| SA-66 | Parcours d'orientation personnalisé : profil cumulé sur la conversation (niveau, domaine, budget, établissement), questions manquantes une seule fois, résultats filtrés par domaine et classés par prix (Souhaila) | `app/services/agent/orientation.py` |
| SA-63 | Sécurité des actions de l'agent : confirmation explicite « oui / non » (5 min, arguments figés, exécution unique), connexion obligatoire si l'outil l'exige, route publique jamais exécutante, journal d'audit (Souhaila) | `app/services/agent/actions.py` |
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

## RAG : réponse avec sources (SA-54 / SA-55)

`POST /api/v1/rag/answer` : `{"question", "language", "establishment_code"?, "formation_id"?}`

1. **Recherche** (SA-53, Marwen) → passages au format 6.4 du document V1.
   ⚠️ En attendant SA-53 : moteur **simulé** sur un **corpus de test fictif**
   (`app/services/rag/data/corpus_test.json`, titres « [TEST] », `"retriever": "simulated"`).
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
Brancher SA-53 : remplacer `get_retriever()` dans `app/services/rag/retriever.py` par le moteur réel.

## Agent : sélection et appel des outils (SA-62)

`POST /api/v1/agent/chat/{session_id}` : `{"message", "language"}` → un tour avec l'agent LangGraph
(SA-61, Oumayma) branché sur les vrais services :

| Intention (LLM, SA-36) | Route | Service appelé |
|---|---|---|
| `information` | `rag` | `/rag/answer` (SA-54/55), limité aux documents autorisés dans `/agent/config` (SA-67) |
| `orientation` | `read_tools` | outils SA-65 : `search_tarifs` si budget, sinon `search_formations` |
| inscription / rendez-vous | `action` | bloqué : confirmation requise (SA-63) |
| `unclear` | `clarification` | question de précision |

**Sélection (déterministe)** : `budget_dt` vient du LLM ; établissement (IIT, ISB, ISA, 2i2s), niveau
(licence/bachelor, master, ingénieur, prépa) et domaine (informatique, gestion…) sont pris **seulement**
s'ils sont écrits dans le message ou sa reformulation. Deux valeurs différentes (« licence ou master ») →
pas de filtre. `search_tarifs` ne reçoit pas le domaine (l'API `/tarifs` ne le filtre pas).

**Réponse** : écrite à partir des données des outils (5 formations max, « … et N autres »). Un tarif
`null` est affiché « non renseigné ». Le mode en ligne / présentiel n'existe pas dans le catalogue : si le
candidat en parle, la réponse le dit au lieu de filtrer. Sans résultat sourcé → « pas d'information vérifiée ».

⚠️ RAG via l'agent : par défaut **aucun document n'est autorisé** (`allowed_source_ids: []`, SA-67).
Le responsable doit ajouter les `document_id` avec `PUT /api/v1/agent/config` (jeton admin), sinon les
questions `information` répondent « pas d'information vérifiée ».

## Parcours d'orientation personnalisé (SA-66)

Pour l'intention `orientation`, l'agent ne cherche pas tout de suite : il construit le **profil** du
candidat sur toute la conversation (messages précédents + message actuel, le plus récent gagne).

1. **Questions** (une à la fois, chacune **une seule fois**, dans la langue du candidat) :
   niveau → domaine → budget. « Peu importe » est accepté : la question n'est pas reposée.
2. **Recherche** (outils SA-65) : `search_tarifs` si un budget est connu, sinon `search_formations`.
3. **Personnalisation** : formations hors du domaine demandé retirées (l'API `/tarifs` ne filtre pas
   le domaine), classement du moins cher au plus cher, rappel du profil utilisé
   (« Selon votre profil : licence · informatique · budget ≤ 6000 DT/an. »).

Règles : un nombre n'est un budget que s'il est annoncé (« budget », « max »…) ou s'il répond à la
question du budget (même règle que le service LLM RC8.1). Une réponse courte (« licence »,
« informatique ») que le LLM classe `unclear` reste dans le parcours ; une vraie question
(« Quelles sont les conditions d'admission ? ») n'est pas détournée et va au RAG.
Le mode en ligne / présentiel est noté mais pas filtré (absent du catalogue).
Les questions du parcours n'ont pas de source (ce ne sont pas des informations) : `read_tools_node`
accepte pour cela le statut `NEEDS_INFO` (petite extension de `nodes.py`, SA-61).

## Sécurité des actions de l'agent (SA-63)

Inscription, confirmer / annuler / reporter un rendez-vous = outils de type `ACTION` : ils modifient
des données et ne sont **jamais** exécutés directement.

1. L'intention doit être déclarée dans `ACTIONS_PAR_INTENTION` et l'outil exister dans le registre
   avec le type `ACTION` (un outil `READ` n'est jamais accepté comme action). Sinon : « action pas
   encore disponible en ligne, contactez l'administration ».
2. Connexion obligatoire si l'outil a `requires_auth` (rôle `anonyme` refusé ; branchement SA-28 à faire).
3. Arguments lus dans le message, **validés avant** de demander la confirmation, puis **figés**.
4. L'agent résume l'action et demande « oui / non » (fr / en / arabizi). Seul un « oui » court et
   explicite (« oui », « je confirme », « ey », « nconfirmi »…) exécute, dans les **5 minutes**, **une
   seule fois** (`call_id` = identifiant de l'action). « Non » annule. Tout autre message rappelle la
   question. Une nouvelle demande remplace l'ancienne.
5. `ToolRegistry.execute(call, confirmed=True)` est réservé à cette couche ; `POST /agent/tools/call`
   renvoie toujours `NEEDS_CONFIRMATION` pour une action.
6. Journal `smartcampus.agent.audit` : demande, exécution, échec, annulation, expiration, refus
   (identifiants, outil, rôle, **noms** des arguments seulement).

⚠️ Aucune API d'action (rendez-vous, inscription) n'existe encore : `ACTIONS_PAR_INTENTION` est vide
et le flux complet est testé avec un outil simulé (`tests/test_agent_sa63.py`). Pour brancher une
action : ajouter l'outil `ACTION` (avec `resume`) au registre, puis son `ActionSpec` à
`ACTIONS_PAR_INTENTION`. Les actions en attente sont gardées en mémoire du processus (une instance
du backend) ; à déplacer en base si plusieurs instances.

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
