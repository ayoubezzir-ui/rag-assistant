import sys

import chromadb
from sentence_transformers import SentenceTransformer

DB_DIR = "chroma_db"
COLLECTION = "python_docs"
MODEL_NAME = "paraphrase-multilingual-MiniLM-L12-v2"

_model = None
_collection = None


def _load():
    global _model, _collection
    if _model is None:
        _model = SentenceTransformer(MODEL_NAME)
        _collection = chromadb.PersistentClient(path=DB_DIR).get_collection(COLLECTION)
    return _model, _collection


def search(query: str, k: int = 4):
    """Retourne les k morceaux les plus proches de la question."""
    model, collection = _load()
    embedding = model.encode([query], normalize_embeddings=True).tolist()
    res = collection.query(query_embeddings=embedding, n_results=k)
    hits = []
    for doc, meta, dist in zip(res["documents"][0], res["metadatas"][0], res["distances"][0]):
        hits.append({
            "text": doc,
            "source": meta["source"],
            "section": meta["section"],
            "score": 1 - dist,
        })
    return hits


if __name__ == "__main__":
    query = " ".join(sys.argv[1:]) or "How do I define a function?"
    for i, h in enumerate(search(query), start=1):
        print(f"\n[{i}] score={h['score']:.2f} | {h['source']} | {h['section']}")
        print(h["text"][:300].replace("\n", " ") + "...")