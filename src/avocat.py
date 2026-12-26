"""Réponses aux questions d'un avocat à partir des documents d'un dossier."""
import re

import numpy as np

from src import lois
from src.dossiers import keyword_scores, search
from src.embeddings import embed
from src.llm import stream

SYSTEM_PROMPT = """Tu aides un avocat à retrouver des informations dans les documents de son dossier.
Règles :
- Utilise uniquement les extraits fournis. N'invente rien et n'ajoute aucune connaissance juridique extérieure.
- Recopie exactement les noms, les dates, les montants et les délais.
- Précise l'article ou le document d'où vient l'information.
- Si plusieurs documents donnent des informations différentes, présente chacune avec son document.
- Ne juge jamais si un délai, une obligation ou une clause a été respecté : donne les faits et les dates des documents, sans conclure. C'est l'avocat qui conclut.
- Si les extraits ne répondent pas à la question, écris seulement : « Je ne trouve pas la réponse dans les documents. »
- Réponds dans la langue de la question, en une à cinq phrases claires. Ne donne pas d'avis juridique."""

LAW_NOT_FOUND = "Je ne trouve pas d'article sur ce sujet dans les textes disponibles."

# Questions qui demandent une appréciation : le petit modèle se trompe en comparant des dates ou des clauses
JUDGEMENT = re.compile(
    r"\b(à temps|en retard|dans les (temps|délais)|respect(e|ée?s?)|conformes?|valables?|valides?|nul(le)?s?|nullité|abusi\w*|"
    r"(?<=est-il )légal|(?<=est-ce )légal|(?<=est-elle )légale|illégal\w*|en tort|fautes?|en droit de|gagner|contester|responsable de|violé\w*|manqu(é|ement)\w*)(?!\w)", re.I)
MIN_QUOTES, MAX_QUOTES = 3, 5  # mieux vaut une phrase de trop qu'un fait oublié
MIN_QUOTE_SCORE = 0.35
SENTENCE_END = re.compile(r"(?<!\bM\.)(?<!\bMme\.)(?<!\bart\.)(?<=[.!?])\s+(?=[A-ZÀ-Ý«])")

NOT_FOUND = "Je ne trouve pas la réponse à cette question dans les documents de ce dossier."
REFUSAL = re.compile(
    r"\bne\s+(la\s+|le\s+|l')?(trouve|peux|parviens)\s+pas\b.*?(répon|document|information|extrait)"
    r"|\b(extraits?|documents?|passages?)\b[^.]{0,60}\bne\s+(contien|mentionn|précis|fourni|indiqu|donn|répond)\w*\s+pas\b"
    r"|\bcannot find\b", re.I | re.S)
NUMBER_WORDS = {
    "un": 1, "une": 1, "deux": 2, "trois": 3, "quatre": 4, "cinq": 5, "six": 6, "sept": 7, "huit": 8, "neuf": 9,
    "dix": 10, "onze": 11, "douze": 12, "quinze": 15, "vingt": 20, "trente": 30, "quarante": 40, "cinquante": 50,
    "soixante": 60, "cent": 100, "mille": 1000,
}


def location(hit: dict) -> str:
    if not hit["page"]:
        return ""
    return f"page {hit['page']}" if hit["page"] == hit["page_end"] else f"pages {hit['page']}-{hit['page_end']}"


def build_prompt(question: str, hits: list) -> str:
    extracts = "\n\n".join(
        "[" + " | ".join(filter(None, [h["document"], location(h), h["section"]])) + "]\n" + h["text"] for h in hits
    )
    return f"Extraits du dossier :\n\n{extracts}\n\nQuestion : {question}"


def quote_facts(question: str, hits: list) -> str:
    """Cite mot pour mot les phrases les plus proches de la question, sans passer par le modèle."""
    sentences = []  # (passage, phrase, phrase suivante)
    for hit in hits:
        lines = [line for line in hit["text"].split("\n") if line != hit["section"]]
        # Dans un PDF, un retour à la ligne coupe les phrases ; ailleurs, il sépare les paragraphes
        blocks = [" ".join(lines)] if hit["ext"] == ".pdf" or hit.get("scanned") else lines
        found = [part.strip() for block in blocks for part in SENTENCE_END.split(block) if len(part.strip()) > 25]
        sentences.extend((hit, part, found[i + 1] if i + 1 < len(found) else "") for i, part in enumerate(found))
    if not sentences:
        return ""
    texts = [sentence for _, sentence, _ in sentences]
    # Sans les noms propres, sinon toute phrase qui cite la personne passe devant le vrai sujet
    topic = re.sub(r"\b(M\.|Mme|Mlle|Me)\s+[A-ZÀ-Ý][\w-]+|(?<=\s)[A-ZÀ-Ý][\w-]+", "", question)
    vectors = np.array(embed([topic] + texts), dtype=np.float32)
    meaning = vectors[1:] @ vectors[0]
    words = keyword_scores(topic, texts)
    score = meaning + 0.25 * words / (words.max() or 1)
    best = [i for n, i in enumerate(np.argsort(-score)[:MAX_QUOTES])
            if score[i] >= MIN_QUOTE_SCORE and (n < MIN_QUOTES or score[i] >= score.max() - 0.2)]
    lines, used = [], set()
    for i in best:
        hit, sentence, following = sentences[i]
        if sentence in used:
            continue
        if following in used:
            following = ""
        used.update((sentence, following))
        sentence = f"{sentence} {following}".strip()
        where = ", ".join(filter(None, [hit["document"], location(hit)]))
        lines.append(f"- **{where}** : « {sentence} »")
    return "\n".join(lines)


def _numbers(text: str) -> set:
    joined = re.sub(r"(?<=\d)[\s\u00a0\u202f.](?=\d{3}\b)", "", text)  # 1 250 et 1.250 deviennent 1250
    return {n.replace(",", ".").lstrip("0") or "0" for n in re.findall(r"\d+(?:[.,]\d+)?", joined)}


def unverified_numbers(answer: str, question: str, hits: list) -> list:
    """Chiffres de la réponse qui n'apparaissent ni dans les passages ni dans la question."""
    source = question + "\n" + build_prompt("", hits)
    known = _numbers(source) | {str(NUMBER_WORDS[w]) for w in re.findall(r"\w+", source.lower()) if w in NUMBER_WORDS}
    known |= {n.split(".")[0] for n in known if n.endswith((".00", ".0"))}
    body = re.sub(r"(?m)^\s*\d+[.)]\s", "", answer)  # numéros de liste
    return sorted(n for n in _numbers(body) if n not in known and n.removesuffix(".00") not in known)


def answer_stream(dossier_id: str, question: str):
    """Produit ("text", morceau) au fil de la rédaction, puis ("done", {texte, trouvé, passages, chiffres à vérifier})."""
    hits = search(dossier_id, question)
    done = {"text": NOT_FOUND, "found": False, "hits": hits, "judgement": False, "unverified": []}
    if hits and JUDGEMENT.search(question):
        if text := quote_facts(question, hits):
            done.update(text=text, found=True, judgement=True)
    elif hits:
        pieces = []
        for piece in stream(SYSTEM_PROMPT, build_prompt(question, hits)):
            pieces.append(piece)
            yield "text", piece
        text = "".join(pieces).strip()
        if not (len(text) < 300 and REFUSAL.search(text)):
            done.update(text=text, found=True, unverified=unverified_numbers(text, question, hits))
    yield "done", done


def law_answer_stream(country: str, question: str):
    """Donne le texte exact des articles. Le modèle ne résume pas la loi : il oubliait des cas et des exceptions."""
    hits, relevant = lois.search(country, question)
    text = "\n\n".join(f"{h['section']}, {h['document']} (version du {h['version']})\n{h['text']}" for h in hits[:lois.SHOWN])
    yield "done", {"text": text if relevant else LAW_NOT_FOUND, "found": relevant, "hits": hits, "judgement": False, "unverified": []}
