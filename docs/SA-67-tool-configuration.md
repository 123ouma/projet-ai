# SA-67 - Configuration des tools SmartCampus AI

## Objectif

Configurer et securiser les outils utilises par
l'agent LangGraph implemente dans SA-61.

## Composants

- tool_config.py : configuration des 8 outils READ.
- tool_policy.py : politique des autorisations.
- tool_selector.py : selection selon intention et budget.
- tool_executor.py : execution controlee des outils.
- tool_adapter.py : integration avec LangGraph.

## Outils disponibles

- list_etablissements
- search_formations
- get_formation
- get_programme
- get_tarifs
- get_conditions
- search_tarifs
- compare_formations

## Securite

- Liste des outils autorises.
- Blocage des outils inconnus.
- Blocage des actions metier.
- Maximum de 5 appels par lot d'execution.
- Validation de la structure des arguments.
- Verification du call_id.
- Gestion des erreurs.
- Rejet des resultats sans sources.

## Architecture

LLM -> LangGraph -> Selector -> Policy -> Executor
-> ToolResult -> Adapter -> Reponse finale.

Le RAG utilise FAISS pour la recherche vectorielle.
Les tools utilisent les API metier via SA-65.

## Validation

SA-61 : 20/20 tests.
SA-67 : 28/28 tests.
Total : 48/48 tests reussis.
Duree observee : 1.72 seconde.

## Limites

Les tests utilisent des services simules.
Integration avec le ToolRegistry reel a valider.
Selection automatique limitee a l'orientation et au budget.
Les actions metier restent bloquees.
La validation metier des arguments depend de SA-65.

## API de configuration responsable

- GET /api/v1/agent/config
- PUT /api/v1/agent/config

Configuration persistante au format JSON :

- allowed_tools : outils metier autorises.
- allowed_source_ids : documents RAG autorises.

## Protection et application

- Authentification administrateur provisoire.
- Verification dynamique des outils autorises.
- Filtrage des documents avant generation LLM.
- Blocage en cas de configuration corrompue.

## Validation finale

- SA-61 : 20 tests.
- SA-67 : 42 tests.
- Total : 62/62 tests reussis en 3.23 secondes.
- Swagger GET : HTTP 200.
- Swagger PUT : HTTP 200.
- Jeton invalide : HTTP 401.

## Limites restantes

Integration avec le retriever FAISS reel et le ToolRegistry SA-65.
Les documents doc-A et doc-B sont fictifs.
Le Dashboard responsable pourra consommer cette API.
Le stockage JSON necessite un volume persistant en Docker.
