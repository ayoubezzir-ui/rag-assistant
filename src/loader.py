import json
from pathlib import Path
from pypdf import PdfReader

RAW_DIR = Path("data/raw")
OUT_FILE = Path("data/processed/pages.jsonl")


def load_pdf(path: Path):
    """Extrait le texte de chaque page d'un PDF."""
    reader = PdfReader(path)
    for i, page in enumerate(reader.pages, start=1):
        text = (page.extract_text() or "").strip()
        if text:
            yield {"source": path.name, "page": i, "text": text}


def main():
    OUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with OUT_FILE.open("w", encoding="utf-8") as f:
        for pdf in sorted(RAW_DIR.glob("*.pdf")):
            for record in load_pdf(pdf):
                f.write(json.dumps(record, ensure_ascii=False) + "\n")
                count += 1
    print(f"{count} pages extraites -> {OUT_FILE}")


if __name__ == "__main__":
    main()