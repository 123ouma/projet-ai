# SmartCampus LLM RC8 — patch de consolidation

Appliquer au dossier `llm_service_final` de la branche locale `feature/llm-dpo-alignment`.
Conserve les routes `/health`, `/understand`, `/api/v1/assistant/understand`, `/generate`, les champs existants et le modèle par défaut `smartcampus-qlora-chat`. `pipeline_version` devient `qlora-v4-rc8`. Pas de RAG, de nouvelle formation ou de poids dans le ZIP.

## Choix de déploiement
QLoRA est le défaut conservateur : sur le dernier petit test brut, la factualité annotée était meilleure que DPO. DPO V1 est disponible via `SMARTCAMPUS_OLLAMA_MODEL=smartcampus-dpo-chat`; les deux modules d'inférence et l'API lisent cette même variable au lancement. DPO V2 reste expérimental. Aucun résultat RC8 en inférence réelle n'est revendiqué.

## Modifications
- Prompt FR/EN renforcé contre les instructions documentaires, informations absentes et contradictions. Deux exemples d'abstention.
- Marqueurs explicites d'injection: abstention avant inférence (pas un filtre universel).
- Vérification de la polarité explicite du bac et de la copie CIN pour l'extraction Arabizi; distinction absence et négation. Pour une question sur un seul champ, rendu focalisé.
- Abstention pour quelques formulations d'information absente (scolarité et début des cours), durée contradictoire, école explicitement différente ou non identifiable. Préserve les chemins courts RC7.
- Contrôle lexical des nombres en génération FR/EN (y compris quelques nombres écrits en lettres avec unités); ce contrôle ne prouve ni la bonne unité, ni la bonne portée sémantique.
- NLU : salutations supplémentaires et inscription positive simple en Arabizi; contrôle du montant explicite et des nombres ajoutés lors de la normalisation. En cas de nombre inventé, préserve le message original. Une intention transactionnelle ne doit jamais déclencher une action sans confirmation et validation backend.

## Tests
- `python -m unittest test_short_followups test_guardrails -v` : 41 tests RC7 + 19 nouveaux, réussis dans l'environnement de préparation, Ollama simulé. Les tests ne prouvent pas un taux d'hallucination réel.
- `python smoke_rc8.py --output D:\SmartCampus-LLM\outputs\rc8_smoke.json` : 18 scénarios de régression via API TestClient et Ollama réel. Nécessite `httpx` (déjà utilisé dans les tests RC7). Aucun serveur FastAPI supplémentaire requis. Rapport de sortie à examiner; l'évaluation qualitative n'est pas automatique.
- `python -m uvicorn api:app --host 127.0.0.1 --port 8001` : démarrage du service pour intégration après tests.

## Limites
Les garde-fous sont des règles lexicales conservatrices, non une garantie de factualité. Peuvent refuser une réponse correcte, notamment si plusieurs programmes sont cités, si l'école n'est pas explicitement identifiée ou si la preuve est formulée autrement. Les nombres peuvent avoir un mauvais sens même s'ils existent dans le contexte. La résistance à une injection non reconnue, la normalisation sémantique, la classification NLU, la génération Arabizi libre et le taux d'abstention restent à mesurer. RAG doit fournir des passages propres, fiables et correctement ciblés. Les anciennes mesures RC7 ne sont pas des résultats RC8. Les scénarios de régression dérivent des erreurs déjà observées; ne pas les présenter comme un test indépendant.
