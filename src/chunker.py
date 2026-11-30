import json
import re
from pathlib import Path

IN_FILE = Path("data/processed/pages.jsonl")
OUT_FILE = Path("data/processed/chunks.jsonl")

CHUNK_SIZE = 1200   # taille cible d'un morceau (en caractères)
OVERLAP = 200       # chevauchement entre deux morceaux
MIN_CHARS = 50      # on ignore les morceaux trop courts

# Ligne de soulignement d'un titre : ====, ----, ****
HEADING_UNDERLINE = re.compile(r"^([=\-*])\1{3,}\s*$")


def split_sections(text: str):
    """Découpe un texte en sections (titre, contenu) grâce aux titres soulignés."""
    sections = []
    title = None
    buffer = []
    for line in text.split("\n"):
        if HEADING_UNDERLINE.match(line) and buffer and buffer[-1].strip():
            new_title = buffer.pop().strip()
            body = "\n".join(buffer).strip()
            if body:
                sections.append((title, body))
            title = new_title
            buffer = []
        else:
            buffer.append(line)
    body = "\n".join(buffer).strip()
    if body:
        sections.append((title, body))
    return sections


def hard_split(paragraph: str, size: int, overlap: int):
    """Coupe un paragraphe trop long en morceaux de taille fixe."""
    step = size - overlap
    return [paragraph[i:i + size] for i in range(0, len(paragraph), step)]


def chunk_text(text: str, size: int = CHUNK_SIZE, overlap: int = OVERLAP):
    """Regroupe les paragraphes en morceaux d'environ `size` caractères."""
    paragraphs = []
    for p in re.split(r"\n\s*\n", text):
        p = p.strip("\n").rstrip()
        if not p.strip():
            continue
        if len(p) > size:
            paragraphs.extend(hard_split(p, size, overlap))
        else:
            paragraphs.append(p)

    chunks = []
    current = ""
    for p in paragraphs:
        if current and len(current) + len(p) + 2 > size:
            chunks.append(current)
            tail = current[-overlap:]
            tail = tail[tail.find(" ") + 1:]  # évite de commencer au milieu d'un mot
            current = f"{tail}\n\n{p}"
        else:
            current = f"{current}\n\n{p}" if current else p
    if current:
        chunks.append(current)
    return [c for c in chunks if len(c) >= MIN_CHARS]


def main():
    if not IN_FILE.exists():
        print(f"{IN_FILE} introuvable. Lance d'abord : python -m src.loader")
        return

    lengths = []
    n = 0
    with IN_FILE.open(encoding="utf-8") as fin, OUT_FILE.open("w", encoding="utf-8") as fout:
        for line in fin:
            record = json.loads(line)
            for title, body in split_sections(record["text"]):
                for chunk in chunk_text(body):
                    n += 1
                    lengths.append(len(chunk))
                    fout.write(json.dumps({
                        "id": f"chunk-{n:05d}",
                        "source": record["source"],
                        "page": record["page"],
                        "section": title,
                        "text": chunk,
                    }, ensure_ascii=False) + "\n")

    if not lengths:
        print("Aucun morceau produit.")
        return
    print(f"{n} morceaux -> {OUT_FILE}")
    print(f"taille moyenne : {sum(lengths) // len(lengths)} caractères "
          f"(min {min(lengths)}, max {max(lengths)})")


if __name__ == "__main__":
    main()