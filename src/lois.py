"""Textes de loi : index par pays et recherche d'articles. Le droit marocain et le droit français ne sont jamais mélangés.

Construire un index : python -m src.lois maroc   (ou france)
"""
import hashlib
import json
import math
import re
import sys
import threading
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

from src.dossiers import DossierError, _words
from src.embeddings import embed

LAWS_DIR = Path(__file__).resolve().parent.parent / "data" / "lois"
COUNTRIES = {"maroc": "Droit marocain", "france": "Droit français"}
SOURCES = {
    "maroc": "Portail juridique du ministère de la Justice (Adala)",
    "france": "Base LEGI de la DILA (Légifrance)",
}
CHUNK_SIZE = 1500
BATCH_SIZE = 32
TOP_K = 8
SHOWN = 3  # articles affichés en entier, les suivants sont proposés en dessous
MAX_REFERENCES = 3
MIN_MEANING = 0.55  # mesuré : hors sujet 0,51 au plus, vraies questions 0,59 au moins
# Noms sous lesquels un avocat désigne un code dans sa question
ALIASES = {
    "Code des obligations et des contrats": r"obligations et (des )?contrats|\bdoc\b",
    "Code de la famille": r"code de la famille|moudawana|mudawana",
    "Code du travail": r"code du travail",
    "Code de commerce": r"code de commerce",
    "Code de procédure civile": r"procedure civile|\bcpc\b",
    "Code pénal": r"code penal",
    "Code civil": r"code civil",
    "Code de la consommation": r"code de la consommation",
    "Loi du 6 juillet 1989 (baux d'habitation)": r"loi (du 6 juillet|de) 1989|89-462",
}
ARTICLE_REF = re.compile(r"\bart(?:icles?|\.)?\s*([lrd])?\.?\s*(premier|1er|\d+(?:-\d+)*)(\s+(?:bis|ter|quater))?", re.I)
REFERENCE = re.compile(r"\barticles?\s+([LRD]\.?\s?)?(\d+(?:-\d+)*)", re.I)
# Mots courants que la loi exprime autrement : ajoutés à la recherche, jamais affichés
GLOSSARY = [
    (r"(deuxieme|seconde|2e|plusieurs) (femme|epouse)s?", "polygamie"),
    (r"\b(vol|voler|vole|voleur)\b", "soustraction frauduleuse d'une chose appartenant à autrui, coupable de vol"),
    (r"cheque (sans provision|en bois|impaye)", "défaut de provision du chèque, tireur, emprisonnement"),
    (r"\b(vire|virer|renvoye|renvoyer|mis a la porte)\b", "licenciement du salarié"),
    (r"\b(patron|chef|boss)\b", "employeur"),
    (r"\b(demission|demissionner)\b", "rupture du contrat de travail par la volonté du salarié, préavis"),
    (r"\b(tuer|tue|assassine|assassiner)\b", "homicide volontaire, meurtre"),
    (r"\b(arnaque|arnaquer|arnaqueur)\b", "escroquerie"),
    (r"\b(frapper|frappe|tabasser|bagarre)\b", "coups et blessures volontaires, violences"),
    (r"\b(loyer impaye|locataire ne paie|locataire ne paye)", "preneur, défaut de paiement du loyer, résiliation du bail"),
    (r"\b(heritage|heriter|heritier)s?\b", "succession, héritiers, parts successorales"),
]

lock = threading.Lock()
loaded = {}


def plain(text: str) -> str:
    return unicodedata.normalize("NFKD", text.lower()).encode("ascii", "ignore").decode()


# ---------- Construction ----------
def split_article(text: str) -> list:
    """Coupe un très long article entre deux lignes."""
    parts, current = [], ""
    for line in text.split("\n"):
        if current and len(current) + len(line) > CHUNK_SIZE:
            parts.append(current)
            current = ""
        current = f"{current}\n{line}".strip()
    return parts + [current] if current else parts


def read_source(country: str):
    data = json.loads((LAWS_DIR / f"{country}.json").read_text(encoding="utf-8"))
    if country == "maroc":
        codes = [{k: c[k] for k in ("code", "version", "pages")} for c in data["codes"]]
        articles = [{**a, "version": c["version"]} for c in data["codes"] for a in c["articles"]]
    else:
        articles = [{**a, "version": data["version"], "page": None, "empty": False} for a in data["articles"]]
        codes = [{"code": name, "version": data["version"], "pages": None} for name in dict.fromkeys(a["code"] for a in articles)]
    for code in codes:
        code["articles"] = sum(a["code"] == code["code"] for a in articles)
    return codes, articles


def _build_keywords(folder: Path, chunks: list):
    """Prépare l'index des mots exacts : pour chaque mot, les passages qui le contiennent et combien de fois."""
    postings, lengths = defaultdict(lambda: ([], [])), []
    for i, c in enumerate(chunks):
        counts = Counter(_words(f"{c['context']} {c['section']} {c['text']}"))
        lengths.append(sum(counts.values()))
        for word, count in counts.items():
            postings[word][0].append(i)
            postings[word][1].append(count)
    words = list(postings)
    starts = np.cumsum([0] + [len(postings[w][0]) for w in words])
    np.savez(folder / "keywords.npz", starts=starts, lengths=np.array(lengths, dtype=np.int32),
             places=np.concatenate([np.array(postings[w][0], dtype=np.int32) for w in words]),
             counts=np.concatenate([np.array(postings[w][1], dtype=np.int32) for w in words]))
    (folder / "words.json").write_text(json.dumps(words), encoding="utf-8")


def embedded_text(chunk: dict) -> str:
    """Texte dont on calcule le sens. Les titres du code disent souvent le sujet que l'article ne répète pas."""
    return f"{chunk['document']} | {chunk['context']}\n{chunk['section']}\n{chunk['text']}"


def _reuse_vectors(folder: Path, chunks: list, vectors: np.ndarray):
    """Mise à jour : reprend les vecteurs des articles qui n'ont pas changé."""
    if not (folder / "articles.json").exists():
        return
    old = json.loads((folder / "articles.json").read_text(encoding="utf-8"))["chunks"]
    known = {hashlib.sha256(embedded_text(c).encode()).digest(): n for n, c in enumerate(old)}
    saved = np.load(folder / "vectors.npy", mmap_mode="r")
    for n, chunk in enumerate(chunks):
        place = known.get(hashlib.sha256(embedded_text(chunk).encode()).digest())
        if place is not None:
            vectors[n] = saved[place]


def build(country: str):
    codes, articles = read_source(country)
    chunks = [
        {"document": a["code"], "article": a["article"], "section": f"Article {a['article']}", "context": a["context"],
         "version": a["version"], "page": a["page"], "id": a.get("id", ""), "empty": a["empty"], "part": n, "text": part}
        for a in articles for n, part in enumerate(split_article(a["text"]))
    ]
    total = len(articles)
    del articles
    folder = LAWS_DIR / f"index_{country}"
    folder.mkdir(exist_ok=True)
    digest = hashlib.sha256()
    for c in chunks:
        digest.update(embedded_text(c).encode())
    # Les vecteurs sont écrits au fur et à mesure sur le disque : peu de mémoire, et une interruption ne perd rien
    partial = folder / f"partiel_{digest.hexdigest()[:16]}.npy"
    if partial.exists():
        vectors = np.lib.format.open_memmap(partial, mode="r+")
    else:
        vectors = np.lib.format.open_memmap(partial, mode="w+", dtype=np.float32, shape=(len(chunks), 1024))
        _reuse_vectors(folder, chunks, vectors)
    todo = [n for n in range(len(chunks)) if not vectors[n, :8].any()]
    for start in range(0, len(todo), BATCH_SIZE):
        batch = todo[start:start + BATCH_SIZE]
        vectors[batch] = embed([embedded_text(chunks[n]) for n in batch])
        if start // BATCH_SIZE % 25 == 0:
            vectors.flush()
            print(f"  {start}/{len(todo)}", flush=True)
    np.save(folder / "vectors.npy", vectors)
    _build_keywords(folder, chunks)
    (folder / "codes.json").write_text(json.dumps(codes, ensure_ascii=False), encoding="utf-8")
    (folder / "articles.json").write_text(json.dumps({"codes": codes, "chunks": chunks}, ensure_ascii=False), encoding="utf-8")
    del vectors  # Windows refuse d'effacer un fichier encore ouvert
    for path in folder.glob("partiel_*.npy"):
        path.unlink()
    print(f"{COUNTRIES[country]} : {total} articles, {len(chunks)} passages indexés")


# ---------- Recherche ----------
def is_ready(country: str) -> bool:
    return country in COUNTRIES and (LAWS_DIR / f"index_{country}" / "articles.json").exists()


def _load(country: str) -> dict:
    with lock:
        if country not in loaded:
            folder = LAWS_DIR / f"index_{country}"
            data = json.loads((folder / "articles.json").read_text(encoding="utf-8"))
            keywords = np.load(folder / "keywords.npz")
            words = {w: n for n, w in enumerate(json.loads((folder / "words.json").read_text(encoding="utf-8")))}
            loaded[country] = {**data, "vectors": np.load(folder / "vectors.npy", mmap_mode="r"), "words": words, **{k: keywords[k] for k in keywords.files}}
        return loaded[country]


def _codes(country: str) -> list:
    """Liste des codes, lue sans charger tous les articles : la page d'accueil n'en a pas besoin."""
    if not is_ready(country):
        return []
    path = LAWS_DIR / f"index_{country}" / "codes.json"
    if not path.exists():
        path.write_text(json.dumps(_load(country)["codes"], ensure_ascii=False), encoding="utf-8")
    return json.loads(path.read_text(encoding="utf-8"))


def info(country: str) -> dict:
    return {"id": country, "name": COUNTRIES[country], "source": SOURCES[country], "codes": _codes(country)}


def _keyword_scores(index: dict, question: str) -> np.ndarray:
    scores, total = np.zeros(len(index["chunks"])), len(index["chunks"])
    average = index["lengths"].mean()
    for word in set(_words(question)):
        n = index["words"].get(word)
        if n is None:
            continue
        span = slice(index["starts"][n], index["starts"][n + 1])
        places, counts = index["places"][span], index["counts"][span]
        rarity = math.log(1 + (total - len(places) + 0.5) / (len(places) + 0.5))
        scores[places] += rarity * counts * 2.5 / (counts + 1.5 * (0.25 + 0.75 * index["lengths"][places] / average))
    return scores


def named_codes(index: dict, question: str) -> set:
    text = plain(question)
    return {c["code"] for c in index["codes"] if c["code"] in ALIASES and re.search(ALIASES[c["code"]], text)}


def cited_articles(index: dict, question: str) -> list:
    """Articles demandés par leur numéro, par exemple « article 230 du DOC » ou « L1234-1 »."""
    wanted = set()
    for match in ARTICLE_REF.finditer(question):
        number = "1" if match[2].lower() in ("premier", "1er") else match[2]
        wanted.add(((match[1] or "") + number + (match[3] or "")).upper().replace("  ", " "))
    codes = named_codes(index, question)
    return [i for i, c in enumerate(index["chunks"])
            if re.sub(r"[.\s*]+(?=\d)", "", c["article"].upper()) in wanted and (not codes or c["document"] in codes)]


def with_legal_terms(question: str) -> str:
    text = plain(question)
    return ". ".join([question] + [terms for pattern, terms in GLOSSARY if re.search(pattern, text)])


def referenced(index: dict, order: list) -> list:
    """Articles du même code auxquels renvoient les articles affichés (« prévu à l'article 19 ci-dessus »)."""
    wanted = []
    for i in order:
        chunk = index["chunks"][i]
        for match in REFERENCE.finditer(chunk["text"].replace("\n", " ")):
            wanted.append((chunk["document"], re.sub(r"[.\s]", "", match[1] or "").upper() + match[2]))
    places = {(c["document"], c["article"].replace(" ", "")): i for i, c in reversed(list(enumerate(index["chunks"])))}
    return [places[key] for key in dict.fromkeys(wanted) if key in places and places[key] not in order][:MAX_REFERENCES]


def search(country: str, question: str, k: int = TOP_K):
    """Retourne (passages de loi, la question est couverte ou non). Un article cité par son numéro passe en premier."""
    index = _load(country)
    terms = with_legal_terms(question)
    query, original = np.array(embed([terms, question]), dtype=np.float32)
    score = np.zeros(len(index["chunks"]))
    meaning = index["vectors"] @ query
    for values, weight in ((meaning, 3), (_keyword_scores(index, terms), 1)):  # le sens trouve mieux que les mots exacts
        for rank, i in enumerate(np.argsort(-values)[:200]):
            if values[i] > 0:
                score[i] += weight / (20 + rank)
    codes = named_codes(index, question)
    for i, chunk in enumerate(index["chunks"]):
        if chunk["empty"] or (codes and chunk["document"] not in codes):
            score[i] = 0
    cited = cited_articles(index, question)[:k]
    order = list(dict.fromkeys(cited + [int(i) for i in np.argsort(-score) if score[i] > 0][:k]))
    order = list(dict.fromkeys(order[:SHOWN] + referenced(index, order[:SHOWN]) + order[SHOWN:]))
    return [{**index["chunks"][i], "document_id": country, "ext": ".pdf", "page_end": index["chunks"][i]["page"]} for i in order[:k]], \
        bool(cited) or terms != question or bool((index["vectors"] @ original).max() >= MIN_MEANING)


def pdf_path(country: str, code: str) -> Path:
    """PDF officiel d'un code, uniquement s'il fait partie des codes indexés."""
    if country == "maroc" and is_ready(country) and code in {c["code"] for c in _load(country)["codes"]}:
        return LAWS_DIR / "maroc" / f"{code}.pdf"
    raise DossierError("Ce texte n'est pas disponible.")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    if len(sys.argv) != 2 or sys.argv[1] not in COUNTRIES:
        sys.exit("Usage : python -m src.lois maroc   (ou france)")
    build(sys.argv[1])
