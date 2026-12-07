
import argparse
import json
import time
import urllib.request
from pathlib import Path
from datetime import datetime

ROOT = Path(__file__).resolve().parents[2]
DATASET = ROOT / "experiments/llm/datasets/smartcampus_qa_experiment.jsonl"
RESULTS = ROOT / "experiments/llm/results"
API_URL = "http://localhost:11434/api/generate"

SYSTEM_PROMPT = """
You are SmartCampus AI, an academic assistant for IIT and ISB in Tunisia.
IIT means the Tunisian institution, never an Indian Institute of Technology.

Answer in the same language as the question:
French -> French
English -> English
Tunisian Arabizi -> Tunisian Arabizi using Latin characters and numbers.

Never copy unrelated example content.
Do not invent university programs, admissions or institutional facts.
If verified information is missing, say so briefly.
Public academic information is not inherently confidential.
"""

EXAMPLES = {
    "fr": [
        ("Quels sont les horaires de la biblioth?que de CampusTest?",
         "Je ne dispose pas des horaires v?rifi?s de cette biblioth?que."),
        ("Comment pr?parer une candidature universitaire?",
         "V?rifie les conditions d'admission et pr?pare les documents demand?s.")
    ],
    "en": [
        ("What are the library hours at CampusTest?",
         "I do not have verified information about its opening hours."),
        ("How can I prepare a university application?",
         "Check the admission requirements and prepare the required documents.")
    ],
    "arabizi": [
        ("Chnowa les horaires mta3 biblioth?que fel CampusTest?",
         "Ma 3andich les horaires mta3 el biblioth?que, donc ma najjemch n2akked."),
        ("Kifech n7adher dossier de candidature?",
         "Abda thabet fel chourout mta3 admission w 7adher les documents elli matloubin.")
    ]
}


def build_prompt(language, question):
    examples = EXAMPLES[language]

    parts = []

    for q, a in examples:
        parts.append(f"Question: {q}\nRéponse: {a}")

    parts.append(f"Question: {question}\nRéponse:")

    return "\n\n".join(parts)


def generate(model, prompt):
    payload = {
        "model": model,
        "system": SYSTEM_PROMPT,
        "prompt": prompt,
        "stream": False,
        "options": {
            "temperature": 0,
            "seed": 42,
            "num_predict": 256
        }
    }

    request = urllib.request.Request(
        API_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"}
    )

    start = time.perf_counter()

    with urllib.request.urlopen(request, timeout=300) as response:
        result = json.loads(response.read().decode("utf-8"))

    elapsed = time.perf_counter() - start

    return result, round(elapsed, 3)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", required=True)
    parser.add_argument("--limit", type=int, default=1)
    args = parser.parse_args()

    RESULTS.mkdir(parents=True, exist_ok=True)

    with DATASET.open(encoding="utf-8") as f:
        dataset = [json.loads(line) for line in f if line.strip()]

    if not 1 <= args.limit <= len(dataset):
        parser.error("La limite doit etre entre 1 et 53.")

    selected = dataset[:args.limit]

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    model_slug = args.model.split(":")[0]

    output_path = RESULTS / (
        f"{model_slug}_few_shot_{timestamp}.jsonl"
    )

    count = 0

    with output_path.open("w", encoding="utf-8") as out:
        for item in selected:
            for alt in item["alternate_questions"]:
                language = alt["language"]
                question = alt["text"]

                prompt = build_prompt(language, question)
                result, latency = generate(args.model, prompt)

                record = {
                    "id": item["id"],
                    "category": item["category"],
                    "language": language,
                    "question": question,
                    "reference_answer_fr": item["answer"],
                    "model": args.model,
                    "experiment": "few_shot",
                    "number_of_examples": len(EXAMPLES[language]),
                    "response": result["response"],
                    "latency_seconds": latency,
                    "prompt_tokens": result.get("prompt_eval_count", 0),
                    "generated_tokens": result.get("eval_count", 0)
                }

                out.write(json.dumps(record, ensure_ascii=False) + "\n")
                out.flush()

                count += 1
                print(f"\n[{count}] {item['id']} - {language}")
                print("Question:", question)
                print("Response:", result["response"])
                print("Latency:", latency, "s")

    print("\nEXPERIMENT COMPLETED")
    print("Total tests:", count)
    print("Results:", output_path)


if __name__ == "__main__":
    main()
