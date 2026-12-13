# RC8.1 — targeted regression patch

Apply on top of RC8. Existing endpoints, request schemas, response keys and default QLoRA model remain unchanged. Pipeline version is qlora-v4-rc8.1. The new mode controlled_admission_evidence uses explicit documentary evidence for simple Arabizi admission questions; unknown or conflicting evidence yields null, not false. Compound questions are left to the existing pipeline. A narrow whole-message rule handles Arabizi weekday/class questions. English normalization retries when common English fragments remain; unreliable translations fall back to the original message, not an invented French translation. This lexical heuristic does not guarantee correct French or semantic equivalence.

Run: python -m unittest test_short_followups test_guardrails test_rc81 -v

67 mocked tests passed in the authoring environment. One existing test input was changed to a library question so that it continues to exercise the numeric hallucination guard rather than the new deterministic schedule route. Smoke script now checks admission intent and null CIN explicitly and verifies the schedule normalization. Run smoke_rc8.py with a new output filename. Actual Ollama results remain to be verified by the user. Smoke tests are targeted regression, not an independent benchmark or a guarantee against hallucinations.
