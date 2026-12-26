import json
import os

import requests
from dotenv import load_dotenv

load_dotenv()

OLLAMA_URL = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434")  # "localhost" ajoute 2 s par appel sous Windows
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen2.5:3b")


def stream(system: str, user: str):
    """Envoie la question et le contexte au modèle local et produit la réponse morceau par morceau."""
    try:
        with requests.post(
            f"{OLLAMA_URL}/api/chat",
            json={
                "model": OLLAMA_MODEL,
                "stream": True,
                "options": {"temperature": 0.2, "num_ctx": 4096},
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
            },
            timeout=300,
            stream=True,
        ) as response:
            if response.status_code == 404:
                raise RuntimeError(f"Modèle absent. Lance : ollama pull {OLLAMA_MODEL}")
            if not response.ok:
                raise RuntimeError(f"Erreur d'Ollama ({response.status_code}) : {response.text[:300]}")
            for line in response.iter_lines():
                if not line:
                    continue
                data = json.loads(line)
                if "error" in data:
                    raise RuntimeError(f"Erreur d'Ollama : {data['error']}")
                yield data["message"]["content"]
    except requests.exceptions.ConnectionError:
        raise RuntimeError(
            "Ollama ne répond pas. Vérifie qu'il est lancé (icône dans la barre des tâches) "
            "ou lance `ollama serve` dans un autre terminal."
        )


def generate(system: str, user: str) -> str:
    """Retourne la réponse complète du modèle."""
    return "".join(stream(system, user))
