import sys

from src.llm import generate
from src.search import search

TOP_K = 4

# En anglais et avec un rappel en fin de message : un petit modèle suit mieux les consignes ainsi
SYSTEM_PROMPT = """You answer questions about Python using excerpts from its documentation.
Rules:
- Use only the excerpts provided. Never invent anything.
- If the excerpts do not contain the answer, just say that you cannot find it in the documentation.
- Answer in one to four full sentences. When the question is about how to do something, add a short code example taken from the excerpts.
- Do not mention the excerpts or their numbers: the program already shows them."""

REMINDER = (
    "Answer in full sentences, in the same language as the question, even to say that you cannot find the answer. "
    "Si la question est en français, réponds entièrement en français."
)


def build_prompt(question: str, hits: list) -> str:
    """Assemble les extraits numérotés et la question."""
    context = "\n\n".join(
        f"[{i}] {h['source']} | {h['section']}\n{h['text']}"
        for i, h in enumerate(hits, start=1)
    )
    return f"Excerpts:\n\n{context}\n\nQuestion: {question}\n\n{REMINDER}"


def answer(question: str, k: int = TOP_K):
    """Retourne la réponse du modèle et les morceaux qui ont servi de contexte."""
    hits = search(question, k=k)
    return generate(SYSTEM_PROMPT, build_prompt(question, hits)), hits


def show(question: str):
    text, hits = answer(question)
    print(f"\n{text}\n\nExtraits fournis au modèle :")
    for i, h in enumerate(hits, start=1):
        print(f"  [{i}] score={h['score']:.2f} | {h['source']} | {h['section']}")


def main():
    # Évite les erreurs d'accents dans le terminal Windows
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    try:
        if len(sys.argv) > 1:
            show(" ".join(sys.argv[1:]))
            return
        print("Pose ta question (Entrée vide pour quitter).")
        while question := input("\n> ").strip():
            show(question)
    except (EOFError, KeyboardInterrupt):
        print()
    except RuntimeError as e:
        print(f"Erreur : {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
