# SmartCampus AI — DPO experiment (RC7)

**Status: draft preferences + validated offline structure. No DPO training run yet.**

## Dataset
- 300 preferences (100 FR, 100 EN, 100 Tunisian Arabizi), grouped in 100 semantic cases. Split by group: 210 train / 30 validation / 60 test. The 34 original seed pairs from Souhaila are preserved in `data/seed_original.jsonl`; the main dataset is re-authored, not a claim that 300 errors were observed.
- 120 business NLU, 120 free generation FR/EN, 20 Arabizi academic classification, 40 Arabizi structured fact extraction. The latter two use the actual `arabizi_v4.py` prompts; they do not change Python's rendering rules. All contexts marked [TEST] are fictional, NOT official fees, dates or policies. `data/arabizi_free_experimental.jsonl` has 60 additional Arabizi free-generation cases, excluded from main training: use only in a separate experiment if changing the serving path. All their scenario splits match the main set.
- Prompt definitions target RC7 commit `5180381`: NLU and free generation prefixes from Souhaila's seed; academic prompts transcribed from `arabizi_v4.py`. Any prompt changes require rebuilding/validating data. Some raw model cases are bypassed by RC7 deterministic rules. Evaluate those separately; do not infer that DPO changes them.
- Main preferences are synthetic draft pairs. The gold responses need a Tunisian speaker and domain reviewer. Some preference pairs isolate style rather than false facts; raw JSON exact match is not a semantic score. A separate benchmark from actual candidate interactions is still needed. The held-out split is scenario-separated, but synthetic families/topics are shared. Do not reuse SA-57 test examples, training SFT test questions, or the held-out DPO groups when mining new pairs.

## First commands (Windows PowerShell, repo root)

```
D:\SmartCampus-LLM\.venv\Scripts\python.exe experiments/llm/dpo/tools/validate_dataset.py
D:\SmartCampus-LLM\.venv\Scripts\python.exe -m pip show torch transformers peft trl datasets accelerate bitsandbytes
nvidia-smi
ollama list
Get-ChildItem 'D:\SmartCampus-LLM\outputs\arabizi_qlora_v2_128\best_adapter'
```

Do not upgrade the existing RC7 environment or overwrite its model. Open `data/review_preferences.csv` in Excel using UTF-8; `decision` = approve/reject. Use `corrected_chosen` and `corrected_rejected` for edits. Keep all IDs, group splits and source contexts unchanged. CSV is a review interface, not a trainer input. Keep it in UTF-8 CSV. Review the seed-derived ideas and correct the language, facts and intent before approving. Never accept a plausible paraphrase as a negative just because Exact Match differs.

## Model-error collection, optional short smoke run
Ollama must be running on 11434 and the model installed. No FastAPI required for raw tests. Run this on TRAIN only; the mined output is a list of possible negatives, not automatic labels.

```
D:\SmartCampus-LLM\.venv\Scripts\python.exe experiments/llm/dpo/tools/run_baseline.py --split train --limit 12 --mine --output D:\SmartCampus-LLM\outputs\dpo_smoke_rc7
```

For actual mining remove `--limit 12`, use a fresh output folder. Optional second pass `--temperature 0.7` is mining only. Review `mined_candidates.jsonl` before using any response as rejected. No automatic merge into training. Preserve all test and validation groups. JSON schema constraints replicate the raw model route for structured outputs; latency is raw Ollama HTTP wall time, not the FastAPI end-to-end latency. Warm-up excluded. Same hardware, model quantization, seed, token budgets, keep-alive and schema settings must be used for comparative runs. Save model digest and dataset hash.

## Freeze before training

```
D:\SmartCampus-LLM\.venv\Scripts\python.exe experiments/llm/dpo/tools/freeze_review.py --review experiments/llm/dpo/data/review_preferences.csv --out D:\SmartCampus-LLM\outputs\dpo_reviewed --reviewer Oumayma
D:\SmartCampus-LLM\.venv\Scripts\python.exe experiments/llm/dpo/tools/run_baseline.py --split test --data-dir D:\SmartCampus-LLM\outputs\dpo_reviewed --output D:\SmartCampus-LLM\outputs\dpo_baseline_test
```

Use a reviewer identifier only if that person has actually completed the review. Freeze before viewing test model results; use validation (never test) for choosing parameters. The test set is excluded from training and candidate mining. Save the frozen files and manifest; do not regenerate them mid-experiment.

## Training plan — not yet executed
Start from original Qwen2.5-1.5B-Instruct + **best SFT adapter**, not the GGUF, using NF4 and PEFT. Use two named copies of the same SFT adapter (trainable policy and frozen reference), or an equivalent frozen SFT reference; do not accidentally disable the SFT adapter and use the base model as reference. A version-compatible TRL trainer must be configured after checking local versions; see https://huggingface.co/docs/trl/v0.26.0/en/dpo_trainer. Candidate parameters: beta 0.1, learning rate 5e-6, batch 1, gradient accumulation 4, 1 epoch initially, gradient checkpointing, seed 42. Verify prompt+completion token lengths before training; do not silently truncate the question or preference. Check memory with one step before full training; 4 GB VRAM may not suffice, use an isolated environment or Colab GPU if needed. Save to a new DPO adapter directory. No deployment until validation and test comparison. The training script depends on actual package versions and is intentionally not shipped as an untested executable trainer.

## Evaluation protocol
Use the same held-out questions and context for all models; evaluate raw structured routes and free-generation paths separately; also run the same RC7 Python integration tests, and RAG end-to-end tests on independent SA-57 questions. Compare raw model SFT vs SFT+DPO under equivalent inference settings. If comparing Zero-Shot / Few-Shot / LoRA / QLoRA / DPO, hold hardware/quantization/token budgets fixed and document prompt differences; not all baselines are yet prepared here. Keep reported metrics per task, per language and denominator; do not aggregate unlike objectives indiscriminately.

For each successful generation annotate `human_review.csv` (blank until a human reviews it):
- `hallucinated`: 1 if at least one false or unsupported factual claim, else 0. Rate = hallucinating responses / annotated generated responses. Unanswered questions are separately assessed for relevance. A refusal is not itself a hallucination.
- `claims_total` and `claims_supported`: count atomic factual claims and those entailed by provided context. Faithfulness = supported / total claims; zero denominator = N/A. Mark unsupported claims even if plausible in the real world. Relevance = 0 irrelevant, 1 partial, 2 fully addresses the question, including justified abstention/clarification. Mean normalized by 2.
- `language_ok` and `concise_ok`: binary human judgment. Arabizi includes natural Tunisian code-switching. Neutral numeric answers can be valid across languages. NLU's French normalized_message is internal and intentional.
- Exact Match: JSON object equality for structured output, whitespace-trimmed exact string equality for free text. Report separately; legitimate paraphrases can fail EM. Intent Accuracy and fact-field accuracy calculated independently.
- Latency: mean measured HTTP wall time of successful raw calls; report failures separately; no score for unrun tests. Human metrics are withheld until all successful free-generation answers in that slice are annotated. Report abstention accuracy in a separate end-to-end evaluation where expected answerability is labeled.

```
D:\SmartCampus-LLM\.venv\Scripts\python.exe experiments/llm/dpo/tools/score.py D:\SmartCampus-LLM\outputs\dpo_baseline_test
```

Current package is an experiment scaffold; no GPU training, no actual model inference, no test accuracy claimed. RC7 stays unchanged. Do not commit private outputs, caches, model weights or user logs.
