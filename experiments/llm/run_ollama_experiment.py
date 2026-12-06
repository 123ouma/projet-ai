
import json
import time
import argparse
import urllib.request
from pathlib import Path
from datetime import datetime

# =====================================
# CONFIGURATION
# =====================================

ROOT = Path(__file__).resolve().parents[2]

DATASET = ROOT / "experiments/llm/datasets/smartcampus_qa_experiment.jsonl"
RESULTS = ROOT / "experiments/llm/results"

MODEL = "qwen2.5:1.5b"
API_URL = "http://localhost:11434/api/generate"

SYSTEM_PROMPT = """
You are a SmartCampus AI assistant.

Answer in the same language as the user's question:
French, English or Tunisian Arabizi.

Do not invent institution-specific information.
If you cannot confirm something, say so clearly.
Give clear and concise answers.
"""

# =====================================
# OLLAMA INFERENCE
# =====================================

def generate_answer(question):

    payload = {
        "model": MODEL,
        "system": SYSTEM_PROMPT,
        "prompt": question,
        "stream": False,
        "options": {
            "temperature": 0,
            "seed": 42,
            "num_predict": 256
        }
    }

    body = json.dumps(payload).encode("utf-8")

    request = urllib.request.Request(
        API_URL,
        data=body,
        headers={"Content-Type": "application/json"}
    )

    start = time.perf_counter()

    with urllib.request.urlopen(request, timeout=300) as response:
        result = json.loads(response.read().decode("utf-8"))

    elapsed = time.perf_counter() - start

    return {
        "response": result["response"],
        "latency_seconds": round(elapsed, 3),
        "total_duration_ms": round(
            result.get("total_duration", 0) / 1_000_000, 2
        ),
        "prompt_tokens": result.get("prompt_eval_count", 0),
        "generated_tokens": result.get("eval_count", 0)
    }

# =====================================
# EXPERIMENT
# =====================================

def run_experiment(limit):

    if not DATASET.exists():
        raise FileNotFoundError(f"Dataset not found: {DATASET}")

    RESULTS.mkdir(parents=True, exist_ok=True)

    with DATASET.open("r", encoding="utf-8") as file:
        dataset = [
            json.loads(line)
            for line in file
            if line.strip()
        ]

    selected = dataset[:limit]

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")

    output_file = RESULTS / f"qwen_zero_shot_{timestamp}.jsonl"

    print(f"Model: {MODEL}")
    print(f"Questions: {len(selected)}")
    print(f"Languages: FR / EN / Arabizi")
    print("-" * 50)

    count = 0

    with output_file.open("w", encoding="utf-8") as output:

        for item in selected:

            for alternative in item.get("alternate_questions", []):

                language = alternative["language"]
                question = alternative["text"]

                print(f"\n[{item['id']}] Language: {language}")
                print(f"Question: {question}")

                metrics = generate_answer(question)

                record = {
                    "id": item["id"],
                    "category": item["category"],
                    "language": language,
                    "question": question,
                    "reference_answer_fr": item["answer"],
                    "model": MODEL,
                    "experiment": "zero_shot",
                    **metrics
                }

                output.write(
                    json.dumps(record, ensure_ascii=False) + "\n"
                )
                output.flush()

                print("Response:", metrics["response"])
                print("Latency:", metrics["latency_seconds"], "seconds")

                count += 1

    print("\n" + "=" * 50)
    print("EXPERIMENT COMPLETED")
    print("Total tests:", count)
    print("Results:", output_file)

# =====================================
# MAIN
# =====================================

if __name__ == "__main__":

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--limit",
        type=int,
        default=1,
        help="Number of QA entries to test"
    )

    args = parser.parse_args()

    run_experiment(args.limit)
