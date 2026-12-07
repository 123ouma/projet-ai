
import requests

BASE_URL = "http://127.0.0.1:8001"

# 1. Test du service
response = requests.get(
    f"{BASE_URL}/health",
    timeout=10
)

response.raise_for_status()

print("Health check:", response.json())

# 2. Questions de test
questions = [
    "Chnowa les conditions d'inscription?",
    "9addech todom el formation?",
    "Quels documents faut-il fournir ?",
    "What are the admission requirements?"
]

# 3. Test de génération
for question in questions:

    response = requests.post(
        f"{BASE_URL}/generate",
        json={
            "question": question,
            "context": ""
        },
        timeout=300
    )

    response.raise_for_status()
    result = response.json()

    print("\n" + "=" * 50)
    print("Question :", question)
    print("Réponse :", result["response"])
    print("Latence :", result["latency_seconds"], "s")

print("\nTests completed.")
