import os

import requests
from dotenv import load_dotenv

load_dotenv()

OLLAMA_URL = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434")  # "localhost" ajoute 2 s par appel sous Windows
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen2.5:3b")


def generate(system: str, user: str) -> str:
    """Envoie la question et le contexte au modèle local et retourne sa réponse."""
    try:
        response = requests.post(
            f"{OLLAMA_URL}/api/chat",
            json={
                "model": OLLAMA_MODEL,
                "stream": False,
                "options": {"temperature": 0.2, "num_ctx": 4096},
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
            },
            timeout=300,
        )
        response.raise_for_status()
    except requests.exceptions.ConnectionError:
        raise RuntimeError(
            "Ollama ne répond pas. Vérifie qu'il est lancé (icône dans la barre des tâches) "
            "ou lance `ollama serve` dans un autre terminal."
        )
    return response.json()["message"]["content"]