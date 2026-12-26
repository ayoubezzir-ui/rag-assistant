import os

import requests
from dotenv import load_dotenv

load_dotenv()

OLLAMA_URL = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434")  # "localhost" ajoute 2 s par appel sous Windows
EMBED_MODEL = os.getenv("EMBED_MODEL", "bge-m3")  # après un changement, relancer src.indexer


def embed(texts: list) -> list:
    """Transforme des textes en vecteurs avec Ollama (sur la carte graphique si possible)."""
    try:
        response = requests.post(
            f"{OLLAMA_URL}/api/embed",
            json={"model": EMBED_MODEL, "input": texts},
            timeout=300,
        )
    except requests.exceptions.ConnectionError:
        raise RuntimeError(
            "Ollama ne répond pas. Vérifie qu'il est lancé (icône dans la barre des tâches) "
            "ou lance `ollama serve` dans un autre terminal."
        )
    if response.status_code == 404:
        raise RuntimeError(f"Modèle absent. Lance : ollama pull {EMBED_MODEL}")
    if not response.ok:
        raise RuntimeError(f"Erreur d'Ollama ({response.status_code}) : {response.text[:300]}")
    return response.json()["embeddings"]
