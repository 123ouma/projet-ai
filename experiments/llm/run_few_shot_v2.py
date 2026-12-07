
"""
SmartCampus AI - Few-Shot V2
Models: Qwen 2.5 1.5B / Gemma 3 1B
Languages: French, English, Tunisian Arabizi
Method: 8-shot prompting, without training or RAG
"""

import argparse
import hashlib
import json
import re
import time
import urllib.error
import urllib.request

from datetime import datetime
from pathlib import Path


# ============================================================
# 1. CONFIGURATION
# ============================================================

ROOT = Path(__file__).resolve().parents[2]

DATASET = (
    ROOT
    / "experiments"
    / "llm"
    / "datasets"
    / "smartcampus_qa_experiment.jsonl"
)

RESULTS_DIR = ROOT / "experiments" / "llm" / "results"

OLLAMA_API = "http://localhost:11434/api/generate"

MODEL_OPTIONS = {
    "temperature": 0,
    "seed": 42,
    "num_predict": 256
}


# ============================================================
# 2. SYSTEM PROMPT
# Identique à notre Few-Shot V1 pour une comparaison contrôlée
# ============================================================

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


# ============================================================
# 3. FEW-SHOT EXAMPLES
# 8 exemples par langue, 24 exemples au total.
#
# Ces exemples enseignent le comportement linguistique,
# pas les faits spécifiques concernant les établissements.
# ============================================================

EXAMPLES = {

    # --------------------------------------------------------
    # FRANÇAIS
    # --------------------------------------------------------

    "fr": [

        (
            "Que signifie un crédit ECTS ?",
            "C'est une unité qui mesure la charge de travail "
            "d'un étudiant dans un programme d'études."
        ),

        (
            "Comment organiser mes révisions avant un contrôle ?",
            "Liste les chapitres, répartis-les sur plusieurs "
            "jours et prévois des exercices et des pauses."
        ),

        (
            "Je peux m'inscrire ?",
            "Tu souhaites t'inscrire à quelle formation "
            "et avec quel diplôme ?"
        ),

        (
            "Quel est le montant exact de cette bourse ?",
            "Je ne peux pas confirmer son montant sans une "
            "annonce officielle ou un document vérifié."
        ),

        (
            "Qu'est-ce qu'un cours hybride ?",
            "C'est un cours qui combine généralement des "
            "activités en présentiel et à distance."
        ),

        (
            "Quels documents dois-je fournir pour ma candidature ?",
            "Cela dépend de la formation et de l'établissement. "
            "Vérifie la liste officielle des pièces demandées."
        ),

        (
            "Ma moyenne me garantit-elle une admission ?",
            "Non, la moyenne seule ne garantit pas l'admission : "
            "il faut vérifier tous les critères de sélection."
        ),

        (
            "J'hésite entre deux spécialités, comment choisir ?",
            "Compare les matières, les prérequis et les débouchés "
            "selon tes centres d'intérêt et ton projet."
        )
    ],


    # --------------------------------------------------------
    # ENGLISH
    # --------------------------------------------------------

    "en": [

        (
            "What does an ECTS credit mean?",
            "It is a unit used to represent student workload "
            "within a study program."
        ),

        (
            "How should I organize revision before an exam?",
            "List the topics, spread them across several days, "
            "and include practice and breaks."
        ),

        (
            "Can I enroll?",
            "Which program do you want to enroll in, "
            "and what qualification do you have?"
        ),

        (
            "What is the exact amount of this scholarship?",
            "I cannot confirm its amount without an official "
            "announcement or verified document."
        ),

        (
            "What is a hybrid course?",
            "It is generally a course combining in-person "
            "and remote learning activities."
        ),

        (
            "Which documents do I need for my application?",
            "That depends on the program and institution. "
            "Check the official list of required documents."
        ),

        (
            "Does my grade guarantee admission?",
            "No. A grade alone does not guarantee admission; "
            "all selection criteria must be checked."
        ),

        (
            "I am choosing between two majors. How should I decide?",
            "Compare courses, prerequisites, and career paths "
            "against your interests and goals."
        )
    ],


    # --------------------------------------------------------
    # TUNISIAN ARABIZI
    # --------------------------------------------------------

    "arabizi": [

        (
            "Chma3neha crédit ECTS fel 9raya?",
            "Crédit ECTS howa unité t9ayes 9addech men "
            "khedma w wa9t yest7a9 el étudiant fel 9raya."
        ),

        (
            "Kifech norganizi révision 9bal el devoir?",
            "A3mel liste mta3 les chapitres, "
            "9assemhom 3la ayyam, "
            "w 5alli wa9t lel exercices w el ra7a."
        ),

        (
            "Najjem nsajjel?",
            "Fi aneh formation t7eb tsajjel, "
            "w chnowa el diplôme elli 3andek?"
        ),

        (
            "9addech montant el bourse hedhi bel dhabt?",
            "Ma najjemch n2akkedlek el montant "
            "bla annonce officielle walla document mou2akked."
        ),

        (
            "Chnoua ya3ni cours hybride?",
            "Cours hybride ya3ni el 9raya tkoun "
            "partie présentiel w partie à distance."
        ),

        (
            "Chnouma les papiers elli lezmini fel candidature?",
            "Hedha yetbaddel 7asb el formation "
            "w el établissement. "
            "Thabet mel liste officielle mta3 les documents."
        ),

        (
            "Ken 3andi moyenne behya, el admission madhmouna?",
            "Le, el moyenne wa7adha ma tdhammenech "
            "el admission. "
            "Lezem thabet men les critères lkol."
        ),

        (
            "N7eb n5ayyer bin zouz spécialités, chna3mel?",
            "9aren bin les matières, les prérequis "
            "w les débouchés, "
            "w chouf chnoua yse3dek fi projetek."
        )
    ]
}


# ============================================================
# 4. BUILD FEW-SHOT PROMPT
# ============================================================

def build_prompt(language, question):

    if language not in EXAMPLES:
        raise ValueError(
            f"Unsupported language: {language}"
        )

    parts = []

    for example_question, example_answer in EXAMPLES[language]:

        parts.append(
            f"Question: {example_question}\n"
            f"Réponse: {example_answer}"
        )

    parts.append(
        f"Question: {question}\n"
        f"Réponse:"
    )

    return "\n\n".join(parts)


# ============================================================
# 5. OLLAMA INFERENCE
# ============================================================

def ollama_generate(model, prompt, timeout=300):

    payload = {
        "model": model,
        "system": SYSTEM_PROMPT,
        "prompt": prompt,
        "stream": False,
        "options": MODEL_OPTIONS
    }

    request = urllib.request.Request(
        OLLAMA_API,
        data=json.dumps(
            payload,
            ensure_ascii=False
        ).encode("utf-8"),
        headers={
            "Content-Type": "application/json"
        },
        method="POST"
    )

    start = time.perf_counter()

    with urllib.request.urlopen(
        request,
        timeout=timeout
    ) as response:

        result = json.loads(
            response.read().decode("utf-8")
        )

    elapsed = time.perf_counter() - start

    return result, round(elapsed, 3)


# ============================================================
# 6. EXPERIMENT
# ============================================================

def main():

    parser = argparse.ArgumentParser(
        description="SmartCampus Few-Shot V2"
    )

    parser.add_argument(
        "--model",
        choices=[
            "qwen2.5:1.5b",
            "gemma3:1b"
        ],
        required=True
    )

    parser.add_argument(
        "--limit",
        type=int,
        default=1
    )

    parser.add_argument(
        "--timeout",
        type=int,
        default=300
    )

    args = parser.parse_args()

    # Load dataset

    if not DATASET.exists():
        parser.error(
            f"Dataset missing: {DATASET}"
        )

    with DATASET.open(
        "r",
        encoding="utf-8"
    ) as file:

        dataset = [
            json.loads(line)
            for line in file
            if line.strip()
        ]

    if not 1 <= args.limit <= len(dataset):
        parser.error(
            f"Limit must be between 1 and {len(dataset)}"
        )

    RESULTS_DIR.mkdir(
        parents=True,
        exist_ok=True
    )

    # Output filename

    timestamp = datetime.now().strftime(
        "%Y%m%d_%H%M%S"
    )

    model_slug = re.sub(
        r"[^A-Za-z0-9._-]",
        "_",
        args.model.split(":")[0]
    )

    output_file = (
        RESULTS_DIR
        / f"{model_slug}_few_shot_v2_{timestamp}.jsonl"
    )

    # Reproducibility

    examples_hash = hashlib.sha256(
        json.dumps(
            EXAMPLES,
            sort_keys=True,
            ensure_ascii=False
        ).encode("utf-8")
    ).hexdigest()

    system_hash = hashlib.sha256(
        SYSTEM_PROMPT.encode("utf-8")
    ).hexdigest()

    count = 0

    # Run experiments

    try:

        with output_file.open(
            "w",
            encoding="utf-8"
        ) as out:

            for item in dataset[:args.limit]:

                for alternative in item["alternate_questions"]:

                    language = alternative["language"].lower()
                    question = alternative["text"]

                    prompt = build_prompt(
                        language,
                        question
                    )

                    try:

                        result, latency = ollama_generate(
                            args.model,
                            prompt,
                            args.timeout
                        )

                    except (
                        urllib.error.URLError,
                        TimeoutError,
                        OSError
                    ) as error:

                        print(
                            "Ollama error:",
                            item["id"],
                            language,
                            error
                        )

                        print(
                            "Partial results:",
                            output_file
                        )

                        raise SystemExit(1) from error

                    # Store response

                    record = {
                        "id": item["id"],
                        "category": item.get("category"),
                        "language": language,
                        "question": question,
                        "reference_answer_fr": item.get("answer"),
                        "model": args.model,
                        "experiment": "few_shot_v2",
                        "example_count": len(
                            EXAMPLES[language]
                        ),
                        "examples_sha256": examples_hash,
                        "system_prompt_sha256": system_hash,
                        "options": MODEL_OPTIONS,
                        "response": result.get(
                            "response", ""
                        ),
                        "latency_seconds": latency,
                        "total_duration_ms": round(
                            result.get("total_duration", 0)
                            / 1_000_000,
                            2
                        ),
                        "prompt_tokens": result.get(
                            "prompt_eval_count"
                        ),
                        "generated_tokens": result.get(
                            "eval_count"
                        )
                    }

                    out.write(
                        json.dumps(
                            record,
                            ensure_ascii=False
                        ) + "\n"
                    )

                    out.flush()

                    count += 1

                    print(
                        f"\n[{count}] {item['id']} - {language}"
                    )

                    print("Question:", question)
                    print("Response:", record["response"])
                    print("Latency:", latency, "s")

    except KeyboardInterrupt:

        print(
            "\nInterrupted. Partial results:",
            output_file
        )

        raise SystemExit(130)

    # Final report

    print("\nEXPERIMENT COMPLETED")
    print("Total tests:", count)
    print("Examples per language:", 8)
    print("Results:", output_file)


# ============================================================
# 7. ENTRY POINT
# ============================================================

if __name__ == "__main__":
    main()
