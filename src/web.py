"""Site local de l'assistant pour avocat. Lancer : python -m src.web"""
import json
import os
import re
import subprocess
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlsplit

import requests

# À régler avant de charger numpy, qui réserve sinon beaucoup de mémoire pour chaque cœur du processeur
os.environ.setdefault("OPENBLAS_NUM_THREADS", "2")

from src import dossiers, lois
from src.avocat import answer_stream, law_answer_stream, location
from src.embeddings import EMBED_MODEL, OLLAMA_URL, embed
from src.llm import OLLAMA_MODEL, generate

HOST = "127.0.0.1"  # accessible uniquement depuis cet ordinateur
PORT = int(os.getenv("PORT", "8765"))
WEB_DIR = Path(__file__).resolve().parent.parent / "web"
FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
}
MAX_QUESTION = 500
MAX_FILE = 50 * 1024 * 1024
FILE_TYPES = {
    ".pdf": "application/pdf",
    ".txt": "text/plain; charset=utf-8",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}
ROUTE = re.compile(r"^/api/dossiers/([0-9a-f]{32})(?:/(documents|ask)(?:/([0-9a-f]{32}))?)?$")
LAW_ROUTE = re.compile(r"^/api/lois/(maroc|france)/(ask|pdf)$")

# "starting", "ready" ou "error"
state = {"status": "starting", "message": ""}


def describe_source(hit: dict) -> dict:
    return {
        "document": hit["document"],
        "document_id": hit["document_id"],
        "ext": hit["ext"],
        "section": hit["section"],
        "location": location(hit),
        "page": hit["page"],
        "text": hit["text"],
        **{key: hit[key] for key in ("context", "version", "id", "scanned") if key in hit},
    }


def ollama_is_up() -> bool:
    try:
        return requests.get(f"{OLLAMA_URL}/api/version", timeout=2).ok
    except requests.exceptions.RequestException:
        return False


def prepare():
    """Démarre Ollama si besoin et charge les modèles, pour que la première réponse soit rapide."""
    state.update(status="starting", message="")
    try:
        if not ollama_is_up():
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            try:
                subprocess.Popen(
                    ["ollama", "serve"], creationflags=flags,
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                )
            except FileNotFoundError:
                raise RuntimeError("Ollama n'est pas installé.")
            for _ in range(30):
                if ollama_is_up():
                    break
                time.sleep(1)
        embed(["test"])
        generate("Reply OK.", "OK")
        state.update(status="ready")
    except Exception as e:
        print(f"Préparation impossible : {e}", flush=True)
        state.update(status="error", message=str(e))


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass  # les questions des utilisateurs ne sont pas affichées dans le terminal

    def _host_is_local(self) -> bool:
        """Refuse les requêtes qu'un site web extérieur ferait passer par le navigateur."""
        return self.headers.get("Host", "") in {f"127.0.0.1:{PORT}", f"localhost:{PORT}"}

    def _send(self, code: int, body: bytes, content_type: str, extra: dict = {}):
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self' data:; frame-ancestors 'none'")
        for name, value in extra.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code: int, data: dict):
        self._send(code, json.dumps(data, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def do_GET(self):
        if not self._host_is_local():
            return self._json(403, {"error": "Accès refusé."})
        path = urlsplit(self.path).path
        if path == "/api/status":
            return self._json(200, {**state, "app": "rag-assistant"})
        if path in FILES:
            name, content_type = FILES[path]
            return self._send(200, (WEB_DIR / name).read_bytes(), content_type)
        self._run(self._get_dossiers, path)

    def do_POST(self):
        self._write("POST")

    def do_DELETE(self):
        self._write("DELETE")

    def _run(self, action, *args):
        """Exécute une action et transforme les erreurs en message lisible."""
        try:
            action(*args)
        except dossiers.DossierError as e:
            self._json(400, {"error": str(e)})
        except ConnectionError:
            pass
        except Exception as e:
            print(f"Erreur : {e}", flush=True)
            self._json(500, {"error": "Une erreur est survenue. Réessayez."})

    def _get_dossiers(self, path: str):
        if path == "/api/dossiers":
            return self._json(200, {"dossiers": dossiers.list_all()})
        if path == "/api/lois":
            return self._json(200, {"lois": [lois.info(country) for country in lois.COUNTRIES]})
        law = LAW_ROUTE.match(path)
        if law and law[2] == "pdf":
            code = parse_qs(urlsplit(self.path).query).get("code", [""])[0]
            return self._send(200, lois.pdf_path(law[1], code).read_bytes(), FILE_TYPES[".pdf"])
        match = ROUTE.match(path)
        if match and not match[2]:
            return self._json(200, dossiers.get(match[1]))
        if match and match[2] == "documents" and match[3]:
            file, document = dossiers.file_path(match[1], match[3])
            how = "attachment" if document["ext"] == ".docx" else "inline"
            return self._send(200, file.read_bytes(), FILE_TYPES[document["ext"]],
                              {"Content-Disposition": f"{how}; filename*=UTF-8''{quote(document['name'])}"})
        self._json(404, {"error": "Page introuvable."})

    def _write(self, method: str):
        url = urlsplit(self.path)
        # L'en-tête X-Assistant ne peut pas être envoyé par un autre site ouvert dans le navigateur
        if not self._host_is_local() or self.headers.get("X-Assistant") != "1":
            self.close_connection = True
            return self._json(403, {"error": "Accès refusé."})
        match = ROUTE.match(url.path)
        is_upload = method == "POST" and match and match[2] == "documents" and not match[3]
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        if not 0 <= length <= (MAX_FILE if is_upload else 20_000):
            self.close_connection = True
            return self._json(413, {"error": "Ce fichier dépasse 50 Mo." if is_upload else "Demande trop longue."})
        body = self.rfile.read(length)
        self._run(self._handle_write, method, url, match, is_upload, body)

    def _handle_write(self, method: str, url, match, is_upload: bool, body: bytes):
        if is_upload:
            name = parse_qs(url.query).get("name", [""])[0]
            return self._json(200, dossiers.add_document(match[1], name, body))
        if method == "DELETE" and match and match[2] == "documents" and match[3]:
            dossiers.delete_document(match[1], match[3])
            return self._json(200, {})
        if method == "DELETE" and match and not match[2]:
            dossiers.delete(match[1])
            return self._json(200, {})
        if method == "POST" and url.path == "/api/retry":
            if state["status"] == "error":
                state.update(status="starting", message="")
                threading.Thread(target=prepare, daemon=True).start()
            return self._json(200, state)
        if method == "POST" and url.path == "/api/dossiers":
            return self._json(200, dossiers.create(self._text(body, "name")))
        if method == "POST" and match and match[2] == "ask" and not match[3]:
            question = self._question(body)
            dossiers.get(match[1])
            return self._answer(answer_stream(match[1], question))
        law = LAW_ROUTE.match(url.path)
        if method == "POST" and law and law[2] == "ask":
            question = self._question(body)
            if not lois.is_ready(law[1]):
                raise dossiers.DossierError("Ces textes de loi ne sont pas encore installés.")
            return self._answer(law_answer_stream(law[1], question))
        self._json(404, {"error": "Page introuvable."})

    def _question(self, body: bytes) -> str:
        question = self._text(body, "question")
        if not question or len(question) > MAX_QUESTION:
            raise dossiers.DossierError(f"La question doit faire entre 1 et {MAX_QUESTION} caractères.")
        return question

    @staticmethod
    def _text(body: bytes, key: str) -> str:
        try:
            return json.loads(body)[key].strip()
        except (ValueError, KeyError, TypeError, AttributeError):
            raise dossiers.DossierError("Demande illisible.")

    def _answer(self, answer):
        """Envoie la réponse au fur et à mesure, une ligne JSON par étape."""
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()

        def line(data: dict):
            self.wfile.write(json.dumps(data, ensure_ascii=False).encode("utf-8") + b"\n")
            self.wfile.flush()

        try:
            for kind, value in answer:
                if kind == "text":
                    line({"type": "text", "text": value})
                else:
                    line({"type": "done", "text": value["text"], "found": value["found"], "unverified": value["unverified"], "judgement": value["judgement"],
                          "sources": [describe_source(h) for h in value["hits"]]})
        except ConnectionError:
            pass  # l'utilisateur a arrêté la réponse ou fermé la page
        except Exception as e:
            print(f"Erreur : {e}", flush=True)
            try:
                line({"type": "error", "text": "L'assistant n'a pas pu répondre. Réessayez dans un instant."})
            except ConnectionError:
                pass


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False  # sous Windows, évite que deux copies partagent le même port


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    url = f"http://{HOST}:{PORT}"
    open_browser = "--sans-navigateur" not in sys.argv
    try:
        server = Server((HOST, PORT), Handler)
    except OSError:
        try:
            already = requests.get(f"{url}/api/status", timeout=3).json().get("app") == "rag-assistant"
        except (requests.exceptions.RequestException, ValueError):
            already = False
        if not already:
            print(f"Le port {PORT} est déjà utilisé par un autre programme.")
            sys.exit(1)
        print("L'assistant est déjà ouvert.")
        if open_browser:
            webbrowser.open(url)
        return

    dossiers.start_worker()
    threading.Thread(target=prepare, daemon=True).start()
    print(f"Assistant ouvert sur {url}  (modèles : {OLLAMA_MODEL}, {EMBED_MODEL})")
    print("Gardez cette fenêtre ouverte. Fermez-la pour arrêter l'assistant.", flush=True)
    if open_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("Assistant arrêté.")


if __name__ == "__main__":
    main()
