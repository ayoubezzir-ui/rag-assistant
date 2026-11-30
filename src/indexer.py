import json
from pathlib import Path

import chromadb
from sentence_transformers import SentenceTransformer

CHUNKS_FILE = Path("data/processed/chunks.jsonl")
DB_DIR = "chroma_db"
COLLECTION = "python_docs"
MODEL_NAME = "paraphrase-multilingual-MiniLM-L12-v2"
BATCH_SIZE = 64


def load_chunks():
    with CHUNKS_FILE.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f]


def main():
    chunks = load_chunks()
    print(f"{len(chunks)} morceaux à indexer")

    model = SentenceTransformer(MODEL_NAME)
    client = chromadb.PersistentClient(path=DB_DIR)

    # On repart de zéro à chaque lancement pour éviter les doublons
    try:
        client.delete_collection(COLLECTION)
    except Exception:
        pass
    collection = client.create_collection(COLLECTION, metadata={"hnsw:space": "cosine"})

    for start in range(0, len(chunks), BATCH_SIZE):
        batch = chunks[start:start + BATCH_SIZE]
        # Le titre de section est ajouté au texte vectorisé pour mieux situer le morceau
        to_embed = [f"{c['section'] or ''}\n{c['text']}" for c in batch]
        embeddings = model.encode(to_embed, normalize_embeddings=True).tolist()
        collection.add(
            ids=[c["id"] for c in batch],
            documents=[c["text"] for c in batch],
            embeddings=embeddings,
            metadatas=[
                {
                    "source": c["source"],
                    "section": c["section"] or "",
                    "page": c["page"] if c["page"] is not None else -1,
                }
                for c in batch
            ],
        )
        print(f"  {min(start + BATCH_SIZE, len(chunks))}/{len(chunks)}")

    print(f"Terminé : {collection.count()} vecteurs dans {DB_DIR}/")


if __name__ == "__main__":
    main()