import json
from pathlib import Path
from pypdf import PdfReader

BASE_DIR = Path("data/raw")
SCAN_DIR = BASE_DIR / "python-3.15-docs-text" / "tutorial"
OUT_FILE = Path("data/processed/pages.jsonl")
EXTENSIONS = {".pdf", ".txt"}


def load_pdf(path: Path):
    """Extrait le texte de chaque page d'un PDF."""
    reader = PdfReader(path)
    for i, page in enumerate(reader.pages, start=1):
        text = (page.extract_text() or "").strip()
        if text:
            yield {"source": path.relative_to(BASE_DIR).as_posix(), "page": i, "text": text}


def load_txt(path: Path):
    """Lit un fichier texte entier."""
    text = path.read_text(encoding="utf-8", errors="ignore").strip()
    if text:
        yield {"source": path.relative_to(BASE_DIR).as_posix(), "page": None, "text": text}


def main():
    if not SCAN_DIR.exists():
        print(f"Dossier introuvable : {SCAN_DIR}")
        return

    files = sorted(p for p in SCAN_DIR.rglob("*") if p.suffix.lower() in EXTENSIONS)
    if not files:
        print(f"Aucun fichier .pdf ou .txt trouvé dans {SCAN_DIR}.")
        return

    OUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with OUT_FILE.open("w", encoding="utf-8") as f:
        for path in files:
            loader = load_pdf if path.suffix.lower() == ".pdf" else load_txt
            for record in loader(path):
                f.write(json.dumps(record, ensure_ascii=False) + "\n")
                count += 1
    print(f"{len(files)} fichiers lus, {count} entrées extraites -> {OUT_FILE}")


if __name__ == "__main__":
    main()