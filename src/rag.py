import re
import sys

from src.llm import stream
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

# Le petit modèle mélange parfois les langues quand il refuse : on remplace par un message fixe
REFUSAL_FR = re.compile(r"\b(ne|n')\s*(la |le |l')?(trouve|peux|ai|parviens) pas\b.*?(trouv|répon|answer|information|document)", re.I | re.S)
REFUSAL_EN = re.compile(r"\b(cannot|can't|could not|couldn't) find\b|\bcannot be found\b", re.I)
NOT_FOUND_FR = "Je ne trouve pas la réponse à cette question dans la documentation."
NOT_FOUND_EN = "I cannot find the answer to this question in the documentation."


def build_prompt(question: str, hits: list) -> str:
    """Assemble les extraits numérotés et la question."""
    context = "\n\n".join(
        f"[{i}] {h['source']} | {h['section']}\n{h['text']}"
        for i, h in enumerate(hits, start=1)
    )
    return f"Excerpts:\n\n{context}\n\nQuestion: {question}\n\n{REMINDER}"


def clean_refusal(text: str):
    """Retourne (texte, trouvé) : un refus court devient un message fixe et propre."""
    if len(text) < 250 and "```" not in text:
        if REFUSAL_FR.search(text):
            return NOT_FOUND_FR, False
        if REFUSAL_EN.search(text):
            return NOT_FOUND_EN, False
    return text, True


def answer_stream(question: str, k: int = TOP_K):
    """Produit ("text", morceau) au fil de la rédaction, puis ("done", {texte final, trouvé, extraits})."""
    hits = search(question, k=k)
    pieces = []
    for piece in stream(SYSTEM_PROMPT, build_prompt(question, hits)):
        pieces.append(piece)
        yield "text", piece
    text, found = clean_refusal("".join(pieces).strip())
    yield "done", {"text": text, "found": found, "hits": hits}


def answer(question: str, k: int = TOP_K):
    """Retourne la réponse du modèle et les morceaux qui ont servi de contexte."""
    for kind, value in answer_stream(question, k):
        if kind == "done":
            return value["text"], value["hits"]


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
