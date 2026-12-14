# SA-61 - Architecture agentique SmartCampus AI

## Objectif

Concevoir et implementer une architecture agentique
modulaire pour le chatbot multilingue SmartCampus.

## Choix technologique

LangGraph 1.3.3 a ete retenu pour :

- La gestion explicite de l'etat.
- Le routage conditionnel.
- L'orchestration des services.
- Le controle des actions metier.
- La testabilite et la modularite.

Alternatives considerees :

- Python classique : orchestration manuelle.
- LangChain : composants reutilisables, orchestration a definir.
- CrewAI : complexite multi-agents non necessaire.

## Architecture

```mermaid
flowchart TD
    START --> load_memory
    load_memory --> understand
    understand --> router
    router -->|information| rag
    router -->|orientation| read_tools
    router -->|registration/confirm/cancel/reschedule| action
    router -->|unclear| clarification
    router -->|error| error
    rag --> save_memory
    read_tools --> save_memory
    action --> save_memory
    clarification --> save_memory
    error --> save_memory
    save_memory --> END


@'
# SA-61 - Architecture agentique SmartCampus AI

## Objectif

Orchestration modulaire du chatbot SmartCampus.

## Technologies

- Python 3.13.7
- LangGraph 1.3.3
- FastAPI
- LLM Qwen2.5 avec QLoRA et DPO corrige

## Architecture

START -> load_memory -> understand -> router

Routes conditionnelles :

- information : RAG
- orientation : READ Tools
- registration : ACTION
- confirm : ACTION
- cancel : ACTION
- reschedule : ACTION
- unclear : Clarification
- error : Error Handler

Toutes les routes convergent vers save_memory puis END.

## Composants

- state.py : etat partage.
- router.py : routage conditionnel.
- dependencies.py : injection des services.
- nodes.py : traitement des demandes.
- graph.py : orchestration LangGraph.

## Securite

- Conservation du message original.
- Blocage des actions metier.
- Rejet des reponses sans sources.
- Gestion des erreurs.
- Clarification des intentions inconnues.

## Validation

- 20 tests unitaires reussis sur 20.
- Duree observee : 2.03 secondes.
- 9 nodes.
- 5 routes conditionnelles.

## Limites

Les services sont simules pendant les tests.
Integration reelle a valider apres fusion des branches.
Les actions metier restent bloquees.
La presence de sources ne garantit pas la factualite.

## Suite

SA-67 : configuration des tools.
