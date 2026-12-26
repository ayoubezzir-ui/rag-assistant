import json
from pathlib import Path

import chromadb

from src.embeddings import embed

CHUNKS_FILE = Path("data/processed/chunks.jsonl")
DB_DIR = "chroma_db"
COLLECTION = "python_docs"
BATCH_SIZE = 32


def load_chunks():
    with CHUNKS_FILE.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f]


def main():
    chunks = load_chunks()
    print(f"{len(chunks)} morceaux à indexer")

    # Tous les vecteurs sont calculés avant de toucher à la base : en cas d'erreur, l'ancienne reste intacte
    embeddings = []
    for start in range(0, len(chunks), BATCH_SIZE):
        batch = chunks[start:start + BATCH_SIZE]
        # Le titre de section est ajouté au texte vectorisé pour mieux situer le morceau
        embeddings.extend(embed([f"{c['section'] or ''}\n{c['text']}" for c in batch]))
        print(f"  {len(embeddings)}/{len(chunks)}", flush=True)

    # On repart de zéro à chaque lancement pour éviter les doublons
    client = chromadb.PersistentClient(path=DB_DIR)
    if COLLECTION in [c.name for c in client.list_collections()]:
        client.delete_collection(COLLECTION)
    collection = client.create_collection(COLLECTION, metadata={"hnsw:space": "cosine"})

    for start in range(0, len(chunks), 1000):
        batch = chunks[start:start + 1000]
        collection.add(
            ids=[c["id"] for c in batch],
            documents=[c["text"] for c in batch],
            embeddings=embeddings[start:start + 1000],
            metadatas=[
                {
                    "source": c["source"],
                    "section": c["section"] or "",
                    "page": c["page"] if c["page"] is not None else -1,
                }
                for c in batch
            ],
        )

    print(f"Terminé : {collection.count()} vecteurs dans {DB_DIR}/")


if __name__ == "__main__":
    main()
