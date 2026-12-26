import json
from pathlib import Path
from pypdf import PdfReader

BASE_DIR = Path("data/raw")
DOCS_DIR = BASE_DIR / "python-3.15-docs-text"
SCAN_DIRS = [DOCS_DIR / name for name in ("tutorial", "faq", "builtins", "howto")]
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
    missing = [d for d in SCAN_DIRS if not d.exists()]
    if missing:
        print(f"Dossier introuvable : {', '.join(map(str, missing))}")
        return

    files = sorted(p for d in SCAN_DIRS for p in d.rglob("*") if p.suffix.lower() in EXTENSIONS)
    if not files:
        print(f"Aucun fichier .pdf ou .txt trouvé dans {DOCS_DIR}.")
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