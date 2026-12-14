# SA-61 - Choix de l'architecture agentique SmartCampus AI

## 1. Objectif

Concevoir une architecture agentique multilingue,
modulaire, securisee et adaptee a l'orientation universitaire.

## 2. Besoins du projet

- Comprendre le francais, l'anglais et l'Arabizi.
- Exploiter le LLM local Qwen2.5 avec QLoRA et DPO.
- Rechercher les informations documentaires via RAG et FAISS.
- Utiliser les outils metier du Backend.
- Conserver le contexte conversationnel.
- Securiser les inscriptions et les rendez-vous.
- Limiter les hallucinations.

## 3. Comparaison des solutions

| Solution | Complexite | Cout | Performances attendues | Adaptation |
|---|---|---|---|---|
| Python classique | Faible au debut | Faible | Peu de surcharge | Moyenne |
| LangChain | Moyenne | Faible en local | Depend des appels LLM | Bonne |
| CrewAI | Plus elevee | Variable | Plusieurs agents peuvent augmenter la latence | Excessive pour nos besoins |
| LangGraph | Moyenne | Faible en local | Routage controle et appels bornes | Tres bonne |

Cette comparaison est qualitative.
Aucun benchmark comparatif de ces frameworks n'a ete realise.
Les couts d'infrastructure et de calcul restent a considerer.

## 4. Solution retenue : LangGraph

LangGraph permet :

- La gestion explicite de l'etat.
- Le routage conditionnel.
- L'injection des dependances.
- La modularite et les tests independants.
- Le controle des actions metier.
- La preparation des validations humaines.

Le choix d'un orchestrateur local limite la dependance
aux services LLM payants.

## 5. Architecture

Utilisateur FR / EN / Arabizi
    -> Memoire conversationnelle
    -> LLM Understand
    -> Agent LangGraph
    -> Routage conditionnel
       - Information : RAG avec FAISS
       - Orientation : READ Tools
       - Inscription et RDV : ACTION
       - Demande ambigue : Clarification
       - Service indisponible : Error Handler
    -> Reponse finale
    -> Sauvegarde de la conversation

## 6. Decisions confiees a l'agent

- Identifier l'intention du candidat via le LLM.
- Selectionner la route de traitement.
- Choisir les outils autorises.
- Exploiter les informations disponibles.
- Demander une clarification si necessaire.
- Formuler une reponse dans la langue du candidat.

## 7. Traitements confies au Backend

- Authentification et autorisation.
- Validation des arguments des outils.
- Consultation des donnees metier.
- Execution des operations autorisees.
- Gestion des inscriptions et rendez-vous.
- Persistance et journalisation.
- Application des politiques de securite.

## 8. Validations humaines necessaires

- Confirmation explicite avant une inscription.
- Confirmation avant modification ou annulation de RDV.
- Intervention administrative en cas de donnees contradictoires.
- Verification humaine lorsque les sources sont insuffisantes.

Le LLM ne peut pas autoriser lui-meme une action metier.
Les actions restent bloquees dans le prototype actuel.

## 9. Implementation

- state.py : etat partage.
- router.py : routage conditionnel.
- dependencies.py : injection des services.
- nodes.py : traitement des demandes.
- graph.py : orchestration LangGraph.

## 10. Validation technique

- Python 3.13.7
- LangGraph 1.3.3
- 9 nodes
- 5 routes conditionnelles
- 20/20 tests unitaires reussis
- Duree observee : 2.03 secondes

## 11. Limites

Les tests sont realises avec des services simules.
L'integration reelle reste a valider.
La presence de sources ne garantit pas la factualite.
Les performances end-to-end ne sont pas encore mesurees.

## 12. Conclusion

LangGraph est retenu pour son compromis entre modularite,
controle, complexite, cout et besoins de SmartCampus AI.
