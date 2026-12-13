# SmartCampus AI - Local LLM Service

## 1. Model

- Base model: Qwen2.5-1.5B-Instruct
- Fine-tuning: QLoRA
- Quantization: GGUF Q4_K_M
- Ollama model: smartcampus-qlora-chat
- Pipeline version: qlora-v4-rc3
- Model size displayed by Ollama: 986 MB
- Deployment: local, CPU requested
- Languages: French, English, Tunisian Arabizi

## 2. Architecture

- Ollama: local LLM inference
- FastAPI: backend integration
- French and English: few-shot generation
- Arabizi: QLoRA extraction, validation rules and controlled generation

## 3. Install the model

Obtain the GGUF model separately from the Git repository.

Place these files in the same directory:

- smartcampus-qlora-q4.gguf
- Modelfile
- Modelfile.smartcampus

Run from that directory:

```bash
ollama create smartcampus-qlora -f Modelfile
ollama create smartcampus-qlora-chat -f Modelfile.smartcampus
ollama list
```

## 4. Install and start the API

From the project root on Windows:

```powershell
cd llm_service_final
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn api:app --host 127.0.0.1 --port 8001
```

Swagger: http://127.0.0.1:8001/docs

## 5. Backend integration

### GET /health

Check service and model availability.

### POST /understand

Extract business intent, budget, study mode and normalized message.

Example:

```json
{
  "message": "Nheb nannuli rendez-vous mte3i.",
  "language": "arabizi"
}
```

Also available through /api/v1/assistant/understand.

The online field is nullable:
- true: online
- false: in-person
- null: unspecified

### POST /generate

Generate an answer using the context retrieved by the RAG.

```json
{
  "question": "9addech soum el formation?",
  "context": "Les frais de formation sont de 5200 DT.",
  "language": "arabizi"
}
```

Read the response field to obtain the final answer.
Supported languages: fr, en, arabizi.
Maximum question/message: 600 characters.
Maximum context: 2500 characters.

The backend must retrieve the RAG context before generation.

## 6. Validation results

RC3 local validation:

- Generation: 6/6 correct responses (manual review)
- Language compliance: 6/6
- Context fidelity: 6/6
- Missing information handling: 2/2
- NLU intent accuracy: 3/3
- NLU budget accuracy: 3/3
- NLU study mode accuracy: 3/3
- NLU semantic normalization fidelity: 2/3
- Average generation latency: 6.27 seconds
- Weight size reduction after quantization: 68.26%

Detailed results: validation_service.json

These results concern a small functional test suite,
not general model performance.

## 7. Run validation

With the API running, open another terminal:

```powershell
cd llm_service_final
.\.venv\Scripts\python.exe test_model.py
```

## 8. Known limitations

- Arabizi controlled generation currently supports admission
  (baccalaureate and ID card), duration in whole years and fees in DT.
- Other Arabizi topics require further development.
- Language must be supplied by the backend.
- French and English generation may contain errors.
- Message normalization may introduce unwanted words.
- Business intents must be validated before executing actions.
- RAM and VRAM consumption have not been measured for RC3.
- Document retrieval is not implemented in this service.
- The API contract still requires backend integration testing.
- Do not expose this API publicly without authentication.

## 9. Model distribution

Large model weights are not included in standard Git.
Transfer the GGUF separately and create the Ollama model locally.


## 10. Download the trained model

GitHub Release:
https://github.com/123ouma/projet-ai/releases/tag/llm-v1.0-rc3

Download smartcampus-qlora-q4.gguf and place it inside
llm_service_final/ollama/ alongside the two Modelfiles.

From the project root:

    cd llm_service_final/ollama
    ollama create smartcampus-qlora -f Modelfile
    ollama create smartcampus-qlora-chat -f Modelfile.smartcampus
    ollama list

Then follow section 4 to start the FastAPI service.

## RC7 - Robust multilingual understanding

- Short Arabizi questions and spelling variants.
- Support for IIT, ISB, ISA and 2I2S.
- Optional conversation history.
- Annual and monthly fee distinction.
- Institution-specific fee validation.
- Safe fallback for invalid NLU output.
- Real Ollama failures remain explicit.

Validation:
- 41/41 simulated regression tests.
- 9 previous local Ollama scenarios executed successfully,
  with remaining normalization limitations.
- 6/6 targeted generation scenarios.

The GGUF model remains unchanged.
The RAG and full backend dialogue integration remain to be validated.

## RC8 — consolidation LLM

Voir `RC8_NOTES.md` pour les changements, le choix du modèle, les tests et les limites. Les résultats historiques ci-dessus concernent RC3/RC7.
