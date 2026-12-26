"""Mesure si la recherche trouve la bonne section. Lancer : python -m eval.eval_search"""
import json
import sys
from pathlib import Path

from src.search import search

QUESTIONS_FILE = Path(__file__).with_name("questions.jsonl")
TOP_K = 4


def is_expected(hit: dict, expected: list) -> bool:
    """Accepte un numéro de section du tutoriel ('4.8') ou 'dossier/fichier.txt#Titre' pour le reste."""
    folder_and_file = "/".join(hit["source"].split("/")[-2:])
    if folder_and_file.startswith("tutorial/"):
        return hit["section"].split(" ", 1)[0].rstrip(".") in expected
    return f"{folder_and_file}#{hit['section']}" in expected


def first_good_rank(hits: list, expected: list):
    """Position (à partir de 1) du premier morceau attendu, ou None s'il est absent."""
    for rank, h in enumerate(hits, start=1):
        if is_expected(h, expected):
            return rank
    return None


def summarize(label: str, ranks: list):
    n = len(ranks)
    top1 = sum(r == 1 for r in ranks)
    topk = sum(r is not None for r in ranks)
    mrr = sum(1 / r for r in ranks if r) / n
    print(f"{label:<10} 1er résultat : {top1}/{n} | dans les {TOP_K} premiers : {topk}/{n} | MRR : {mrr:.2f}")


def main():
    # Évite les erreurs d'accents dans le terminal Windows
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    with QUESTIONS_FILE.open(encoding="utf-8") as f:
        questions = [json.loads(line) for line in f if line.strip()]

    ranks = {"en": [], "fr": []}
    on_topic, off_topic = [], []
    for q in questions:
        hits = search(q["question"], k=TOP_K)
        best = hits[0]["score"]
        if not q["sections"]:
            off_topic.append(best)
            print(f"[hors sujet] {best:.2f} | {q['question']}")
            continue
        on_topic.append(best)
        rank = first_good_rank(hits, q["sections"])
        ranks[q["lang"]].append(rank)
        print(f"[{'rang ' + str(rank) if rank else 'RATÉ'}] {best:.2f} | {q['question']}")
        if rank != 1:
            print(f"    attendu : {', '.join(q['sections'])}")
            print(f"    trouvé  : {' ; '.join(h['source'].split('/')[-1] + ' > ' + h['section'] for h in hits)}")

    print("\n=== Résultats ===")
    summarize("Total", ranks["en"] + ranks["fr"])
    summarize("Anglais", ranks["en"])
    summarize("Français", ranks["fr"])
    print(f"Meilleur score, questions sur le sujet : {min(on_topic):.2f} à {max(on_topic):.2f}")
    print(f"Meilleur score, questions hors sujet   : {min(off_topic):.2f} à {max(off_topic):.2f}")


if __name__ == "__main__":
    main()
