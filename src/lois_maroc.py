"""Extrait article par article les codes marocains (PDF officiels du ministère de la Justice, portail Adala).

Lancer : python -m src.lois_maroc   (télécharge les PDF absents dans data/lois/maroc/)
"""
import json
import re
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from urllib.parse import quote

import requests
from pypdf import PdfReader

LAWS_DIR = Path(__file__).resolve().parent.parent / "data" / "lois"
PDF_DIR = LAWS_DIR / "maroc"
OUT_FILE = LAWS_DIR / "maroc.json"

PORTAL = "https://adala.justice.gov.ma/api/"
PDF_FILES = {
    "Code des obligations et des contrats": "uploads/2024/02/28/Code des Obligations et des Contrats_compressed-1709126934943.pdf",
    "Code de la famille": "uploads/2024/12/12/DAHIR N° 1-04-22 PORTANT PROMULGATION DE LA LOI.PDF-1734012188728.pdf",
    "Code du travail": "uploads/2024/04/30/code du travail-1714463246806.pdf",
    "Code de commerce": "uploads/2024/03/01/Code de commerce_compressed-1709282723074.pdf",
    "Code de procédure civile": "uploads/2024/02/28/Code de procédure civile-1709129409071.pdf",
    "Code pénal": "uploads/2025/04/03/Dahir n° 1-59-413 portant approbation du texte du code penal-1743685280109.pdf",
}

# Dans ces PDF, la taille des caractères distingue le texte (14), les notes de bas de page (12) et les appels de note (moins de 10).
# Sans ce tri, « Article 27 » suivi de la note 7 se lit « Article 277 ».
MIN_BODY_SIZE = 13
ARTICLE = re.compile(r"^article\s*(premier|\d+(?:\s*[-–.]\s*\d+)*)\s*((?:bis|ter|quater|quinquies)\b)?\s*[:.]?\s*$", re.I)
LEVELS = ["PARTIE", "LIVRE", "TITRE", "SOUS-TITRE", "CHAPITRE", "SECTION", "SOUS-SECTION", "PARAGRAPHE"]
HEADING = re.compile(r"^(PARTIE|LIVRE|TITRE|SOUS[- ]TITRE|CHAPITRE|SECTION|SOUS[- ]SECTION|PARAGRAPHE)\b", re.I)
ORDINAL = re.compile(r"^(premi[eè]re?|deuxi[eè]me|troisi[eè]me|quatri[eè]me|cinqui[eè]me)\s+partie\b", re.I)
VERSION = re.compile(r"consolidée\s+(?:en\s+date\s+)?du\s+(\d{1,2}(?:er)?\s+\w+\s+\d{4})", re.I)
ORNAMENT = re.compile(r"\s*\bS\s?I{1,3}\s?:\s?D\b.*$")  # titres décoratifs illisibles du code pénal
EMPTY_TEXT = "Cet article n'a plus de texte dans cette version consolidée : il est probablement abrogé."
PAGE_NUMBER = re.compile(r"^[-–\s]*\d{1,3}[-–\s]*$")


def page_lines(page) -> list:
    """Lignes (taille, texte) du corps de la page, sans les notes."""
    lines, last_y = [], None

    def visit(text, cm, tm, font, size):
        nonlocal last_y
        real = abs(size * (tm[3] or tm[0]) * (cm[3] or 1))
        if not text.strip("\n") or real < MIN_BODY_SIZE:
            return
        y = tm[5] * (cm[3] or 1) + cm[5]
        if last_y is None or abs(y - last_y) > 3:
            lines.append([real, ""])
        last_y = y
        lines[-1][1] += text.replace("\n", "")
        if text.strip():
            lines[-1][0] = max(lines[-1][0], real)

    page.extract_text(visitor_text=visit)
    return [(size, " ".join(text.split())) for size, text in lines if text.strip()]


def tidy(line: str) -> str:
    """Retire les ornements et les lettres imprimées deux fois (« TTIITTRREE »)."""
    line = ORNAMENT.sub("", line)
    return re.sub(r"[^\W\d_]{6,}|::", lambda m: m[0][::2] if m[0][::2] == m[0][1::2] else m[0], line)


def article_name(match, previous: int) -> str:
    """Numéro de l'article, sans l'appel de note resté collé (50370 après 502 : article 503, note 70)."""
    if match[1].lower() == "premier":
        return "1"
    name = re.sub(r"\s*[-–.]\s*", "-", match[1])
    if name.isdigit() and int(name) > previous + 200 and name.startswith(str(previous + 1)):
        name = str(previous + 1)
    return name + (f" {match[2].lower()}" if match[2] else "")


def level_of(line: str):
    if ORDINAL.match(line):
        return 0
    match = HEADING.match(line)
    return LEVELS.index(match[1].upper().replace(" ", "-")) if match else None


def read_code(path: Path) -> dict:
    reader = PdfReader(path)
    front = " ".join(" ".join((page.extract_text() or "").split()) for page in reader.pages[:3])
    version = VERSION.search(front)
    articles, headings, current, open_heading = [], {}, None, None
    for number, page in enumerate(reader.pages, start=1):
        for size, line in page_lines(page):
            line = tidy(line)
            if not line or PAGE_NUMBER.match(line):
                continue
            previous = int(re.match(r"\d+", articles[-1]["article"])[0]) if articles else 0
            match = ARTICLE.match(line)
            if match and size <= 14.4 and match[1] != str(previous + 1):
                match = None  # simple renvoi à un autre article dans une phrase
            level = level_of(line) if size > 14.4 or line.isupper() else None
            if match:
                name = article_name(match, previous)
                if name == "1":
                    articles.clear()  # les articles précédents sont ceux du dahir de promulgation, pas du code
                current = {"code": path.stem, "article": name, "page": number, "lines": [],
                           "context": " > ".join(headings[k] for k in sorted(headings))}
                articles.append(current)
                open_heading = None
            elif level is not None:
                headings = {k: v for k, v in headings.items() if k < level}
                headings[level] = line
                open_heading, current = level, None
            elif open_heading is not None and (size > 14.4 or line.isupper()):
                headings[open_heading] += " " + line  # titre sur plusieurs lignes
            elif current is not None:
                current["lines"].append(line)
    for article in articles:
        article["text"] = "\n".join(article.pop("lines"))
        article["empty"] = len(article["text"]) < 15
        if article["empty"]:
            article["text"] = EMPTY_TEXT
    return {"code": path.stem, "version": version[1] if version else "", "pages": len(reader.pages), "articles": articles}


def download():
    PDF_DIR.mkdir(parents=True, exist_ok=True)
    for name, address in PDF_FILES.items():
        path = PDF_DIR / f"{name}.pdf"
        if path.exists():
            continue
        print(f"Téléchargement : {name}", flush=True)
        response = requests.get(PORTAL + quote(address), timeout=120)
        response.raise_for_status()
        if not response.content.startswith(b"%PDF"):
            raise RuntimeError(f"Le portail n'a pas renvoyé un PDF pour : {name}")
        path.write_bytes(response.content)


def check(code: dict):
    """Signale ce qui paraît anormal dans la numérotation."""
    numbers = [int(re.match(r"\d+", a["article"])[0]) for a in code["articles"]]
    jumps = [f"{a}→{b}" for a, b in zip(numbers, numbers[1:]) if b - a not in (0, 1)]
    twice = [n for n, count in Counter(a["article"] for a in code["articles"]).items() if count > 1]
    empty = [a["article"] for a in code["articles"] if a["empty"]]
    print(f"{code['code']} ({code['version'] or 'VERSION INCONNUE'}) : {len(numbers)} articles, jusqu'à {max(numbers)}")
    print(f"   sauts : {jumps[:12]}  doublons : {twice[:12]}  vides : {empty[:12]}")


def main():
    download()
    with ProcessPoolExecutor(3) as pool:
        codes = list(pool.map(read_code, sorted(PDF_DIR.glob("*.pdf"))))
    for code in codes:
        check(code)
    OUT_FILE.write_text(json.dumps({"codes": codes}, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
