"""Télécharge les codes français en vigueur (base officielle LEGI de la DILA, Licence Ouverte).

Lancer : python -m src.lois_france   (environ 1,2 Go à télécharger ; une coupure reprend où elle s'était arrêtée)
"""
import html
import json
import re
import tarfile
import time
import xml.etree.ElementTree as ET
from datetime import date
from pathlib import Path

import requests

URL = "https://echanges.dila.gouv.fr/OPENDATA/LEGI/"
LAWS_DIR = Path(__file__).resolve().parent.parent / "data" / "lois"
OUT_FILE = LAWS_DIR / "france.json"
DOWNLOADS = LAWS_DIR / "telechargement"  # archives, effacées à la fin
TEXTS = {
    "LEGITEXT000006070721": "Code civil",
    "LEGITEXT000006072050": "Code du travail",
    "LEGITEXT000005634379": "Code de commerce",
    "LEGITEXT000006070716": "Code de procédure civile",
    "LEGITEXT000006070719": "Code pénal",
    "LEGITEXT000006069565": "Code de la consommation",
    "JORFTEXT000000509310": "Loi du 6 juillet 1989 (baux d'habitation)",
}
ARTICLE = re.compile(r"((?:LEGI|JORF)TEXT\d+)/article/.*/(LEGIARTI\d+)\.xml$")


def clean(element) -> str:
    """Texte d'un article, avec un retour à la ligne par alinéa."""
    raw = ET.tostring(element, encoding="unicode")
    raw = re.sub(r"<(br|p|/p|/tr|/li|/div)\b[^>]*>", "\n", raw)
    text = html.unescape(re.sub(r"<[^>]+>", " ", raw))
    return "\n".join(filter(None, (" ".join(line.split()) for line in text.split("\n"))))


def parse(data: bytes, code: str) -> dict:
    root = ET.fromstring(data)
    value = lambda path: (root.findtext(path) or "").strip()
    body = root.find(".//BLOC_TEXTUEL/CONTENU")
    return {
        "code": code,
        "article": value(".//META_ARTICLE/NUM"),
        "state": value(".//META_ARTICLE/ETAT"),
        "start": value(".//META_ARTICLE/DATE_DEBUT"),
        "end": value(".//META_ARTICLE/DATE_FIN"),
        "context": " > ".join(" ".join(t.itertext()).strip() for t in root.findall(".//CONTEXTE//TITRE_TM")),
        "text": clean(body) if body is not None else "",
    }


def download(name: str) -> Path:
    """Télécharge une archive en reprenant après chaque coupure."""
    path = DOWNLOADS / name
    size = int(requests.head(URL + name, timeout=60).headers["Content-Length"])
    failures, shown = 0, -1
    while (done := path.stat().st_size if path.exists() else 0) < size:
        try:
            with requests.get(URL + name, headers={"Range": f"bytes={done}-"}, stream=True, timeout=60) as response:
                response.raise_for_status()
                if done and response.status_code != 206:
                    raise RuntimeError("Le serveur refuse la reprise du téléchargement.")
                with path.open("ab") as file:
                    for block in response.iter_content(1 << 20):
                        file.write(block)
                        done += len(block)
                        if size > 50_000_000 and done * 20 // size > shown:
                            shown = done * 20 // size
                            print(f"  {done * 100 // size} % de {size // 1_000_000} Mo", flush=True)
            failures = 0
        except requests.exceptions.RequestException:
            failures += 1
            if failures > 20:
                raise
            time.sleep(min(60, 3 * failures))
    if path.stat().st_size != size:
        path.unlink()
        raise RuntimeError(f"Archive abîmée : {name}. Relancez la commande.")
    return path


def read_archive(path: Path, articles: dict):
    with path.open("rb") as file:
        with tarfile.open(fileobj=file, mode="r|gz") as archive:
            n = 0
            while (member := archive.next()) is not None:
                archive.members.clear()  # sinon Python garde des millions d'entrées en mémoire
                n += 1
                if n % 200_000 == 0:
                    print(f"  {n} fichiers lus, {len(articles)} articles retenus", flush=True)
                match = ARTICLE.search(member.name)
                if match and match[1] in TEXTS:
                    article = parse(archive.extractfile(member).read(), TEXTS[match[1]])
                    if article["end"] > date.today().isoformat():
                        articles[match[2]] = article
                    else:
                        articles.pop(match[2], None)  # ancienne version : inutile de la garder en mémoire
                elif member.name.endswith(".dat") and "suppression" in member.name:
                    for line in archive.extractfile(member).read().decode("utf-8", "ignore").split():
                        articles.pop(line.rsplit("/", 1)[-1], None)


def main():
    listing = requests.get(URL, timeout=60).text
    full = sorted(set(re.findall(r"Freemium_legi_global_(\d{8}-\d{6})\.tar\.gz", listing)))[-1]
    daily = sorted(d for d in set(re.findall(r"LEGI_(\d{8}-\d{6})\.tar\.gz", listing)) if d > full)
    articles = {}
    DOWNLOADS.mkdir(parents=True, exist_ok=True)
    print(f"Archive complète du {full}…", flush=True)
    read_archive(download(f"Freemium_legi_global_{full}.tar.gz"), articles)
    for day in daily:
        read_archive(download(f"LEGI_{day}.tar.gz"), articles)
    print(f"{len(daily)} mises à jour appliquées", flush=True)

    today = date.today().isoformat()
    current = [{**a, "id": i} for i, a in articles.items()
               if a["text"] and a["state"].startswith(("VIGUEUR", "ABROGE_DIFF")) and a["start"] <= today < a["end"]]
    missing = [code for code in TEXTS.values() if not any(a["code"] == code for a in current)]
    if missing:  # on garde les archives : pas besoin de tout retélécharger après correction
        raise SystemExit(f"Aucun article trouvé pour : {', '.join(missing)}. Vérifiez les identifiants dans TEXTS.")
    version = (daily or [full])[-1][:8]
    OUT_FILE.write_text(json.dumps({"version": f"{version[:4]}-{version[4:6]}-{version[6:]}", "articles": current}, ensure_ascii=False), encoding="utf-8")
    for path in DOWNLOADS.glob("*.tar.gz"):
        path.unlink()
    DOWNLOADS.rmdir()
    for code in TEXTS.values():
        print(f"  {code} : {sum(a['code'] == code for a in current)} articles en vigueur")


if __name__ == "__main__":
    main()
