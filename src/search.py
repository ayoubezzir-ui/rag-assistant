import sys

import chromadb
from chromadb.errors import NotFoundError

from src.embeddings import embed
from src.indexer import COLLECTION, DB_DIR

_collection = None


def _query(embedding: list, k: int):
    """Interroge la base, et la rouvre si elle a été recréée par src.indexer entre-temps."""
    global _collection
    if _collection is not None:
        try:
            return _collection.query(query_embeddings=[embedding], n_results=k)
        except NotFoundError:
            pass
    try:
        _collection = chromadb.PersistentClient(path=DB_DIR).get_collection(COLLECTION)
        return _collection.query(query_embeddings=[embedding], n_results=k)
    except NotFoundError:
        raise RuntimeError("Base introuvable ou en cours de création. Lance : python -m src.indexer")


def search(query: str, k: int = 4):
    """Retourne les k morceaux les plus proches de la question."""
    res = _query(embed([query])[0], k)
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