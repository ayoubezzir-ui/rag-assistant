"""Dossiers de l'avocat : import, découpage et recherche. Chaque dossier est isolé dans son propre répertoire."""
import json
import math
import queue
import re
import shutil
import threading
import unicodedata
import uuid
from collections import Counter
from datetime import datetime
from pathlib import Path

import numpy as np
import pypdfium2 as pdfium
from docx import Document
from docx.table import Table
from PIL import Image, ImageOps
from pypdf import PdfReader

from src import ocr
from src.embeddings import embed

ROOT = Path(__file__).resolve().parent.parent / "data" / "dossiers"
IMAGES = {".jpg", ".jpeg", ".png"}
EXTENSIONS = {".pdf", ".docx", ".txt"} | IMAGES
CHUNK_SIZE = 1200
MIN_CHARS = 30
BATCH_SIZE = 32
TOP_K = 5

ID = re.compile(r"[0-9a-f]{32}")
# "ARTICLE 5 - DURÉE", "Titre II", "Annexe 1 : ..." mais pas "Article 1103 du Code civil"
NAMED_HEADING = re.compile(
    r"^(ARTICLE|Article|TITRE|Titre|CHAPITRE|Chapitre|SECTION|Section|ANNEXE|Annexe|CLAUSE|Clause)"
    r"\s+(\d+(\.\d+)*|[IVXLC]+|1er|premier|PREMIER|unique|UNIQUE)\s*([-–—:.].*)?$"
)
NUMBERED_HEADING = re.compile(r"^\d{1,2}(\.\d{1,2})*\s*[.)-]?\s+[A-ZÀ-Ý][^.;:]{2,80}$")
PAGE_NUMBER = re.compile(r"^(page\s*)?\d+\s*((/|sur)\s*\d+)?$", re.I)
STOPWORDS = set(
    "le la les un une des du de d l et ou a au aux en dans par pour sur avec sans que qui quoi quel quelle quels "
    "quelles est sont ce cet cette ces son sa ses il elle ils elles se ne pas plus the of to and in is are what".split()
)

lock = threading.RLock()
jobs = queue.Queue()


class DossierError(Exception):
    """Erreur dont le message peut être montré à l'utilisateur."""


# ---------- Stockage ----------
def _folder(dossier_id: str) -> Path:
    if not ID.fullmatch(dossier_id) or not (ROOT / dossier_id / "dossier.json").exists():
        raise DossierError("Ce dossier n'existe plus.")
    return ROOT / dossier_id


def get(dossier_id: str) -> dict:
    with lock:
        return json.loads((_folder(dossier_id) / "dossier.json").read_text(encoding="utf-8"))


def _save(dossier: dict):
    path = ROOT / dossier["id"] / "dossier.json"
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(dossier, ensure_ascii=False, indent=1), encoding="utf-8")
    temp.replace(path)


def list_all() -> list:
    with lock:
        found = [json.loads(p.read_text(encoding="utf-8")) for p in ROOT.glob("*/dossier.json")]
    return sorted(found, key=lambda d: d["created"], reverse=True)


def create(name: str) -> dict:
    name = " ".join(name.split())[:80]
    if not name:
        raise DossierError("Donnez un nom au dossier.")
    dossier = {"id": uuid.uuid4().hex, "name": name, "created": datetime.now().isoformat(), "documents": []}
    with lock:
        (ROOT / dossier["id"] / "files").mkdir(parents=True)
        (ROOT / dossier["id"] / "index").mkdir()
        _save(dossier)
    return dossier


def delete(dossier_id: str):
    with lock:
        shutil.rmtree(_folder(dossier_id))


def _find(dossier: dict, document_id: str) -> dict:
    for document in dossier["documents"]:
        if document["id"] == document_id:
            return document
    raise DossierError("Ce document n'existe plus.")


def file_path(dossier_id: str, document_id: str):
    document = _find(get(dossier_id), document_id)
    return _folder(dossier_id) / "files" / (document["id"] + document["ext"]), document


def add_document(dossier_id: str, name: str, content: bytes) -> dict:
    """Enregistre le fichier, puis le lit et l'indexe en arrière-plan."""
    name = Path(name.replace("\\", "/")).name.strip()[:150]
    ext = Path(name).suffix.lower()
    if ext not in EXTENSIONS:
        raise DossierError("Format non accepté. Utilisez un fichier PDF, Word (.docx), texte (.txt) ou une photo (.jpg, .png).")
    if not content:
        raise DossierError("Ce fichier est vide.")
    with lock:
        dossier = get(dossier_id)
        if any(d["name"].lower() == name.lower() for d in dossier["documents"]):
            raise DossierError("Un document porte déjà ce nom dans le dossier.")
        document = {"id": uuid.uuid4().hex, "name": name, "ext": ext, "status": "processing", "message": "", "pages": None}
        (_folder(dossier_id) / "files" / (document["id"] + ext)).write_bytes(content)
        dossier["documents"].append(document)
        _save(dossier)
    jobs.put((dossier_id, document["id"]))
    return document


def delete_document(dossier_id: str, document_id: str):
    with lock:
        dossier = get(dossier_id)
        document = _find(dossier, document_id)
        folder = _folder(dossier_id)
        for path in (folder / "files" / (document_id + document["ext"]),
                     folder / "index" / f"{document_id}.json", folder / "index" / f"{document_id}.npy"):
            path.unlink(missing_ok=True)
        dossier["documents"].remove(document)
        _save(dossier)


# ---------- Lecture ----------
def _read_pdf(path: Path):
    try:
        reader = PdfReader(path)
        if reader.is_encrypted and not reader.decrypt(""):
            raise DossierError("Ce PDF est protégé par un mot de passe.")
        pages = [(i, (page.extract_text() or "").strip()) for i, page in enumerate(reader.pages, start=1)]
    except DossierError:
        raise
    except Exception:
        raise DossierError("Ce PDF est illisible ou abîmé.")
    empty = [i for i, text in pages if len(text) < 15]
    scanned, doubtful = {}, []
    if empty and ocr.is_available():
        scanned, doubtful = _read_scanned(path, empty)
    ignored = [i for i in empty if i not in scanned]
    if len(ignored) == len(pages):
        raise DossierError("Ce document est un scan illisible. Scannez-le à nouveau, bien droit, à 300 points par pouce (ppp)."
                           if ocr.is_available() else "Ce PDF est une image scannée : son texte ne peut pas être lu sur cet ordinateur.")
    warnings = []
    if scanned:
        warnings.append("Texte lu sur un scan : vérifiez les chiffres et les noms sur l'original.")
    if doubtful:
        warnings.append(f"Scan peu net, erreurs probables : {_page_list(doubtful)}.")
    if ignored:
        warnings.append(f"Sans texte lisible, donc ignorées : {_page_list(ignored)}.")
    lines = [(i, line, False) for i, text in pages for line in scanned.get(i, text).split("\n")]
    return lines, len(pages), " ".join(warnings), sorted(scanned)


def _page_list(pages: list) -> str:
    return ("page " if len(pages) == 1 else "pages ") + ", ".join(map(str, pages[:10])) + ("…" if len(pages) > 10 else "")


def _read_scanned(path: Path, numbers: list):
    """Lit les pages sans texte. Retourne ({page: texte}, pages peu nettes) ; une page illisible est absente."""
    texts, doubtful = {}, []
    document = pdfium.PdfDocument(path)
    try:
        for number in numbers:
            page = document[number - 1]
            text = ocr.read_page(page)
            if len(text) >= 15 and ocr.quality(text) >= ocr.MIN_QUALITY:
                texts[number] = text
                if ocr.page_dpi(page) < ocr.MIN_DPI:
                    doubtful.append(number)
            page.close()
    finally:
        document.close()
    return texts, doubtful


def _read_image(path: Path):
    if not ocr.is_available():
        raise DossierError("Les photos de documents ne peuvent pas être lues sur cet ordinateur.")
    try:
        with Image.open(path) as image:
            text = ocr.read_image(ImageOps.exif_transpose(image))
    except (OSError, Image.DecompressionBombError):
        raise DossierError("Cette image est illisible ou abîmée.")
    if len(text) < MIN_CHARS or ocr.quality(text) < ocr.MIN_QUALITY:
        raise DossierError("Le texte de cette photo n'est pas lisible. Reprenez-la bien à plat, nette et bien éclairée.")
    return [(1, line, False) for line in text.split("\n")], 1, "Texte lu sur une photo : vérifiez les chiffres et les noms sur l'original.", [1]


def _read_docx(path: Path):
    lines = []
    try:
        for block in Document(str(path)).iter_inner_content():
            if isinstance(block, Table):
                for row in block.rows:
                    cells = []
                    for cell in row.cells:  # une cellule fusionnée est répétée
                        text = " ".join(cell.text.split())
                        if not cells or cells[-1] != text:
                            cells.append(text)
                    lines.append((None, " | ".join(cells), False))
            else:
                is_heading = block.style is not None and block.style.name.startswith(("Heading", "Titre"))
                lines.extend((None, line, is_heading) for line in block.text.split("\n"))
    except Exception:
        raise DossierError("Ce fichier Word est illisible ou abîmé.")
    return lines, None, "", []


def _read_txt(path: Path):
    raw = path.read_bytes()
    for encoding in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return [(None, line, False) for line in raw.decode(encoding).splitlines()], None, "", []
        except UnicodeDecodeError:
            continue


def read_document(path: Path):
    """Retourne ([(page, ligne, est_un_titre)], nombre de pages, avertissement, pages lues sur un scan)."""
    readers = {".pdf": _read_pdf, ".docx": _read_docx, ".txt": _read_txt, **dict.fromkeys(IMAGES, _read_image)}
    lines, pages, warning, scanned = readers[path.suffix](path)
    if sum(len(line) for _, line, _ in lines) < MIN_CHARS:
        raise DossierError("Aucun texte lisible dans ce document.")
    return lines, pages, warning, scanned


# ---------- Découpage ----------
def _is_heading(line: str) -> bool:
    return len(line) < 120 and bool(NAMED_HEADING.match(line) or NUMBERED_HEADING.match(line))


def _split_long(line: str) -> list:
    """Coupe un très long paragraphe entre deux phrases."""
    parts, current = [], ""
    for sentence in re.split(r"(?<=[.;!?])\s+", line):
        while len(sentence) > CHUNK_SIZE:
            parts.append(sentence[:CHUNK_SIZE])
            sentence = sentence[CHUNK_SIZE:]
        if current and len(current) + len(sentence) > CHUNK_SIZE // 2:
            parts.append(current)
            current = sentence
        else:
            current = f"{current} {sentence}".strip()
    return parts + [current] if current else parts


def split_document(lines: list) -> list:
    """Découpe par article ou par titre, en gardant les pages de chaque morceau."""
    chunks, current, section = [], [], ""

    def flush():
        text = "\n".join(line for _, line in current).strip()
        if len(text) >= MIN_CHARS:
            pages = [page for page, _ in current if page]
            chunks.append({"text": text, "section": section, "page": min(pages, default=None), "page_end": max(pages, default=None)})

    for page, raw, styled in lines:
        line = " ".join(raw.split())
        if not line or PAGE_NUMBER.match(line):
            continue
        if styled or _is_heading(line):
            flush()
            current, section = [(page, line)], line[:120]
            continue
        for part in _split_long(line) if len(line) > CHUNK_SIZE // 2 else [line]:
            if current and sum(len(text) + 1 for _, text in current) + len(part) > CHUNK_SIZE:
                flush()
                current = current[-2:] if sum(len(text) for _, text in current[-2:]) < CHUNK_SIZE // 3 else current[-1:]
                if len(current[-1][1]) > CHUNK_SIZE // 3:
                    current = []
            current.append((page, part))
    flush()
    return chunks


# ---------- Indexation ----------
def _index(dossier_id: str, document_id: str):
    path, document = file_path(dossier_id, document_id)
    result = {"status": "ready", "message": ""}
    try:
        lines, pages, warning, scanned = read_document(path)
        chunks = split_document(lines)
        if not chunks:
            raise DossierError("Aucun texte lisible dans ce document.")
        vectors = []
        for start in range(0, len(chunks), BATCH_SIZE):
            vectors.extend(embed([f"{document['name']} | {c['section']}\n{c['text']}" for c in chunks[start:start + BATCH_SIZE]]))
        result.update(pages=pages, message=warning, scanned=scanned)
    except DossierError as e:
        result = {"status": "error", "message": str(e)}
    except Exception as e:
        print(f"Import impossible : {e}", flush=True)
        result = {"status": "error", "message": "L'import a échoué. Supprimez ce document, puis réessayez."}

    with lock:  # le document a pu être supprimé pendant la lecture
        dossier = get(dossier_id)
        document = _find(dossier, document_id)
        if result["status"] == "ready":
            index = _folder(dossier_id) / "index"
            (index / f"{document_id}.json").write_text(json.dumps(chunks, ensure_ascii=False), encoding="utf-8")
            np.save(index / f"{document_id}.npy", np.array(vectors, dtype=np.float32))
        document.update(result)
        _save(dossier)


def _work():
    while True:
        job = jobs.get()
        try:
            _index(*job)
        except DossierError:
            pass  # dossier ou document supprimé entre-temps
        except Exception as e:
            print(f"Import interrompu : {e}", flush=True)
        finally:
            jobs.task_done()


def start_worker():
    """Lance l'import en arrière-plan et reprend les documents interrompus."""
    ROOT.mkdir(parents=True, exist_ok=True)
    for dossier in list_all():
        for document in dossier["documents"]:
            if document["status"] == "processing":
                jobs.put((dossier["id"], document["id"]))
    threading.Thread(target=_work, daemon=True).start()


# ---------- Recherche ----------
def _words(text: str) -> list:
    plain = unicodedata.normalize("NFKD", text.lower()).encode("ascii", "ignore").decode()
    # Racine grossière : "loyers" et "loyer", "résiliation" et "résilier" se rapprochent
    return [w if w.isdigit() else w[:6] for w in re.findall(r"[a-z0-9]+", plain) if w not in STOPWORDS]


def keyword_scores(question: str, texts: list) -> np.ndarray:
    """Score BM25 : utile pour les noms propres, les montants et « article 7 »."""
    documents = [Counter(_words(t)) for t in texts]
    average = sum(sum(d.values()) for d in documents) / len(documents) or 1
    scores = np.zeros(len(texts))
    for word in set(_words(question)):
        containing = sum(word in d for d in documents)
        if not containing:
            continue
        rarity = math.log(1 + (len(texts) - containing + 0.5) / (containing + 0.5))
        for i, d in enumerate(documents):
            if d[word]:
                scores[i] += rarity * d[word] * 2.5 / (d[word] + 1.5 * (0.25 + 0.75 * sum(d.values()) / average))
    return scores


def search(dossier_id: str, question: str, k: int = TOP_K) -> list:
    """Retourne les k passages les plus utiles du dossier, en croisant le sens et les mots exacts."""
    chunks, vectors = [], []
    with lock:
        index = _folder(dossier_id) / "index"
        for document in get(dossier_id)["documents"]:
            if document["status"] == "ready":
                for chunk in json.loads((index / f"{document['id']}.json").read_text(encoding="utf-8")):
                    chunks.append({**chunk, "document": document["name"], "document_id": document["id"], "ext": document["ext"],
                                   "scanned": bool(chunk["page"] and set(range(chunk["page"], chunk["page_end"] + 1)) & set(document.get("scanned", [])))})
                vectors.append(np.load(index / f"{document['id']}.npy"))
    if not chunks:
        return []
    query = np.array(embed([question])[0], dtype=np.float32)
    meaning = np.concatenate(vectors) @ query
    words = keyword_scores(question, [f"{c['document']} {c['section']} {c['text']}" for c in chunks])
    score = np.zeros(len(chunks))
    for values in (meaning, words):
        for rank, i in enumerate(np.argsort(-values)):
            if values[i] > 0:
                score[i] += 1 / (20 + rank)
    return [chunks[i] for i in np.argsort(-score)[:k]]
