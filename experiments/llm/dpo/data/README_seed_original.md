# Paires DPO de départ pour SmartCampus (RC7)

Préparé par Souhaila (SD) à partir des tests d'intégration SA-36 / SA-54 / SA-55 avec le service RC7 (`qlora-v4-rc7`).

## Contenu

`dpo_seed_smartcampus.jsonl` contient 34 paires au format préférence conversationnel de TRL (`prompt` / `chosen` / `rejected`).

| Tâche | Paires | Ce que ça corrige |
|---|---|---|
| `understand` | 18 | confirm/cancel inversés, « rendez-vous » seul classé orientation, négations, prix ou année pris pour un budget, correction de budget, mode en ligne/présentiel, `language` qui doit rester arabizi, `normalized_message` sans faits ajoutés |
| `generate` | 16 | contexte RAG à plusieurs sources (choisir le bon passage), chiffres inventés, inscription vs total, réponse quand le contexte ne contient pas l'information, langue imposée par `LANGUAGE`, pas d'en-têtes `[Source n]` dans la réponse, instruction cachée dans un document |

Chaque ligne a aussi `id`, `task` et `why` (la raison de la paire). Supprime ces colonnes si ton script ne les accepte pas.

## Les prompts sont exactement ceux de RC7

- `understand` : le system `NLU` de `api.py`, les 8 exemples `NLU_EXAMPLES`, puis `LANGUAGE: … / MESSAGE: …`.
- `generate` : le system `multilingual.SYSTEM`, les 3 exemples `EXAMPLES`, puis `LANGUAGE: … / CONTEXT: … / QUESTION: …`.

Le CONTEXT a le format que le backend envoie vraiment (SA-54) : `[Source n] — ÉTABLISSEMENT — titre — p. X`, puis le passage, avec 2 500 caractères au maximum.

Si tu changes les prompts dans le service, il faut régénérer les paires avec les nouveaux prompts.

## Limites, à lire avant d'entraîner

1. **34 paires, c'est un point de départ.** Pour un vrai DPO, il en faut plutôt quelques centaines. Utilise-les comme modèles de cas à multiplier (autres formulations, autres établissements, autres langues).
2. **Les `rejected` sont écrits à la main.** Ils imitent les erreurs observées. C'est mieux de les remplacer ou de les compléter par de vraies sorties du modèle actuel (température > 0, puis tu gardes les mauvaises).
3. **Les chiffres viennent des documents [TEST] fictifs** du backend. Ce n'est pas grave, parce que le modèle doit apprendre à recopier le contexte, pas à retenir des chiffres. Mais ne les présente pas comme officiels.
4. **Garde un jeu de test séparé**, que tu n'utilises pas pour entraîner. Vérifie aussi que le modèle ne régresse pas sur tes tests RC7 (`test_short_followups.py`).
5. **Les problèmes de code ne se règlent pas avec DPO :** 502 au lieu de 503 quand Ollama est arrêté, route alias `/api/v1/assistant/understand`.

## Exemple avec TRL

```python
from datasets import load_dataset
from trl import DPOConfig, DPOTrainer

ds = load_dataset("json", data_files="dpo_seed_smartcampus.jsonl")["train"]
ds = ds.remove_columns(["id", "task", "why"]).train_test_split(test_size=0.15, seed=42)
args = DPOConfig(output_dir="dpo-smartcampus", beta=0.1, learning_rate=5e-6,
                 num_train_epochs=3, per_device_train_batch_size=2, gradient_accumulation_steps=4)
trainer = DPOTrainer(model=model, ref_model=None, args=args, train_dataset=ds["train"],
                     eval_dataset=ds["test"], processing_class=tokenizer, peft_config=lora_config)
trainer.train()
```

`beta`, `learning_rate` et le nombre d'epochs sont des valeurs de départ, à ajuster avec tes propres essais.
