#!/usr/bin/env python3
"""El Chismoso - web server.

Serves the page, receives letters (PDF or image), sends them to Claude Code to be
read following rules/letter.md and saves the result in letters/<id>/.
Uses only the Python standard library.

Environment variables:
  CHISMOSO_HOST     (default 0.0.0.0, reachable from the local network)
  CHISMOSO_PORT     (default 8080; the systemd service uses 80)
  CHISMOSO_LETTERS  (default ./letters, where the letters are saved)
  See also app/processing.py (CHISMOSO_CLAUDE, CHISMOSO_MODEL, CHISMOSO_TIMEOUT).

Everything the person sees (error messages included) is in Spanish; the rest is English.
"""
import json
import mimetypes
import os
import queue
import re
import secrets
import shutil
import sys
import threading
import time
import unicodedata
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
import migrate  # noqa: E402
import processing  # noqa: E402

HOST = os.environ.get("CHISMOSO_HOST", "0.0.0.0")
PORT = int(os.environ.get("CHISMOSO_PORT", "8080"))
STARTED = time.time()
STATIC = Path(__file__).resolve().parent / "static"
DEFAULT_LETTERS = processing.ROOT / "letters"
LETTERS = Path(os.environ.get("CHISMOSO_LETTERS", DEFAULT_LETTERS))
# What tools/backup.sh leaves after each run (see backup_state). The backup is optional.
BACKUP_STATUS = Path(os.environ.get("CHISMOSO_BACKUP_STATUS", processing.ROOT / "backup-status.json"))
BACKUP_CONFIG = processing.ROOT / "backup.env"
BACKUP_STALE_HOURS = 36             # no good backup for this long: warn, even if nothing "failed"
MAX_BYTES = 25 * 1024 * 1024        # per file
MAX_FILES = 20                      # per letter (the tray)
MAX_TOTAL = 100 * 1024 * 1024       # all the files of one letter together
EXTENSIONS = {".pdf", ".png", ".jpg", ".jpeg", ".webp", ".gif"}
ID_RE = re.compile(r"^\d{8}-\d{6}-[0-9a-f]{3}$")

letter_queue: "queue.Queue[str]" = queue.Queue()
# Questions have their own queue and worker, so a question does not wait behind
# long letters. Among themselves, one at a time.
chat_queue: "queue.Queue[tuple]" = queue.Queue()
chat_lock = threading.Lock()
MAX_QUESTION = 2000
# Files (not folders) inside letters/: the letter listings only look at folders.
MEMORY_CHAT = LETTERS / "_memory.json"   # history of questions about ALL the letters
INDEX = LETTERS / "_index.json"          # a card per letter, so Claude can find them quickly


# ---------- storage ----------

def write_json(path: Path, data) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def letter_dir(letter_id: str):
    return LETTERS / letter_id if ID_RE.match(letter_id) else None


def original_files(folder: Path) -> list:
    """The files of the letter, in order: original.pdf (a single one) or original-01.jpg, original-02.pdf..."""
    return sorted(p for p in folder.glob("original*.*") if p.is_file())


def existing_tags() -> list:
    seen = set()
    for folder in LETTERS.iterdir():
        result = read_json(folder / "result.json") if folder.is_dir() else None
        if result:
            seen.update(result.get("tags", []))
    return sorted(seen)


def letter_summary(folder: Path) -> dict:
    status = read_json(folder / "status.json") or {}
    result = read_json(folder / "result.json") or {}
    return {
        "id": folder.name,
        "status": status.get("status", "error"),
        "message": status.get("message", ""),
        "name": status.get("name", ""),
        "files": status.get("files") or [status.get("name", "")],
        "created": status.get("created", ""),
        "title": result.get("title", ""),
        "sender": result.get("sender", ""),
        "type": result.get("type", ""),
        "letter_date": result.get("letter_date", ""),
        "urgency": result.get("urgency", ""),
        "summary": result.get("summary", ""),
        "tags": result.get("tags", []),
    }


_summary_cache: dict = {}   # letter id -> (mtimes of its json files, summary)


def _mtime(path: Path) -> int:
    try:
        return path.stat().st_mtime_ns
    except OSError:
        return 0


def list_summaries() -> list:
    """The summary of every letter, newest first. Each one is re-read only when its
    status.json or result.json changed, so listing thousands of letters just costs a stat() each."""
    global _summary_cache
    fresh, out = {}, []
    for folder in sorted((p for p in LETTERS.iterdir() if p.is_dir()), key=lambda p: p.name, reverse=True):
        key = (_mtime(folder / "status.json"), _mtime(folder / "result.json"))
        cached = _summary_cache.get(folder.name)
        summary = cached[1] if cached and cached[0] == key else letter_summary(folder)
        fresh[folder.name] = (key, summary)
        out.append(summary)
    _summary_cache = fresh
    return out


POPULAR_TAGS = 8   # tags sent with every page of the library (the most used ones)


def tag_counts(summaries: list) -> list:
    """[(tag, number of letters)], the most used first (ties: alphabetical)."""
    counts: dict = {}
    for c in summaries:
        for tag in c["tags"]:
            counts[tag] = counts.get(tag, 0) + 1
    return sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))


def search_tags(query: str, limit: int) -> list:
    """Tags that contain the query (the ones that start with it first), as {"tag", "count"}."""
    query = query.strip().lstrip("#").lower()
    found = [(tag, n) for tag, n in tag_counts(list_summaries()) if query in tag]
    found.sort(key=lambda kv: not kv[0].startswith(query))   # stable: keeps the usage order inside each group
    return [{"tag": tag, "count": n} for tag, n in found[:limit]]


def letters_page(limit: int, offset: int, tag: str) -> dict:
    """One page of the library. Filtering by tag applies to ALL the letters, not just the visible ones."""
    everything = list_summaries()
    matching = [c for c in everything if not tag or tag in c["tags"]]
    return {
        "items": matching[offset:offset + limit],
        "total": len(matching),                       # letters that match the tag filter
        "all": len(everything),                       # every letter in the library
        "tags": [{"tag": tag, "count": n} for tag, n in tag_counts(everything)[:POPULAR_TAGS]],   # the most used
        "pending": sum(c["status"] in ("queued", "processing") for c in everything),
    }


MAX_TAG_LEN = 40
MAX_TAGS = 20
tags_lock = threading.Lock()


def normalize_tag(raw: str) -> str:
    """'  #Mi Carta Áé ' -> 'mi-carta-ae': lowercase, no accents, only a-z, 0-9 and hyphens (like the tags Claude makes)."""
    text = unicodedata.normalize("NFKD", str(raw)).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:MAX_TAG_LEN].strip("-")


def add_tag(folder: Path, raw: str):
    """Add a tag the person chose to a ready letter. Returns (http status, body)."""
    tag = normalize_tag(raw)
    if not tag:
        return 400, {"error": "Escribe una etiqueta con letras o números."}
    with tags_lock:
        result = read_json(folder / "result.json")
        if (read_json(folder / "status.json") or {}).get("status") != "ready" or not isinstance(result, dict):
            return 409, {"error": "Espera a que termine de leer la carta antes de etiquetarla."}
        tags = list(result.get("tags") or [])
        if tag not in tags:
            if len(tags) >= MAX_TAGS:
                return 409, {"error": f"Ya tiene {MAX_TAGS} etiquetas, que es el máximo."}
            tags.append(tag)
            result["tags"] = tags
            write_json(folder / "result.json", result)
            write_index()   # so the questions about the whole library see it too
    return 200, {"tags": tags, "added": tag}


def with_cited_letters(entries: list) -> list:
    """Memory chat entries come with the title of each letter Claude used, so the page
    does not need the whole library loaded to show them."""
    out = []
    for e in entries:
        cited = []
        for letter_id in e.get("letters") or []:
            folder = letter_dir(letter_id)
            if folder and folder.is_dir():
                s = letter_summary(folder)
                cited.append({"id": s["id"], "title": s["title"], "name": s["name"]})
        out.append({**e, "cited": cited})
    return out


def chat_path(folder: Path) -> Path:
    return folder / "chat.json"


def read_chat(path: Path) -> list:
    data = read_json(path)
    return data if isinstance(data, list) else []


def new_question(path: Path, letter_id, question: str) -> dict:
    """Save the question as pending and queue it. letter_id=None: question about the whole memory."""
    entry = {
        "id": secrets.token_hex(4), "question": question, "answer": "",
        "status": "pending", "message": "", "date": time.strftime("%Y-%m-%dT%H:%M:%S"),
    }
    with chat_lock:
        chat = read_chat(path)
        chat.append(entry)
        write_json(path, chat)
    chat_queue.put((letter_id, entry["id"]))
    return entry


def update_question(path: Path, question_id: str, **fields) -> None:
    with chat_lock:
        if not path.parent.is_dir():
            return  # the letter was deleted while Claude was answering
        chat = read_chat(path)
        found = [e for e in chat if e.get("id") == question_id]
        if not found:
            return  # the history was cleared in the meantime
        found[0].update(fields)
        write_json(path, chat)


def write_index() -> int:
    """A card per ready letter, so Claude can quickly find the ones that matter
    (by tag, sender, date...) without opening all of them. Returns how many there are."""
    cards = []
    for folder in sorted(LETTERS.iterdir()):
        if not folder.is_dir():
            continue
        status = read_json(folder / "status.json") or {}
        result = read_json(folder / "result.json")
        if status.get("status") != "ready" or not result:
            continue
        cards.append({
            "id": folder.name, "file": status.get("name", ""), "uploaded": status.get("created", ""),
            **{k: result.get(k) for k in ("title", "sender", "type", "letter_date", "urgency", "tags",
                                          "summary", "deadlines", "amounts", "actions")},
        })
    write_json(INDEX, cards)
    return len(cards)


def set_status(folder: Path, status: str, message: str = "") -> None:
    current = read_json(folder / "status.json") or {}
    current.update({"status": status, "message": message})
    write_json(folder / "status.json", current)


# ---------- worker: one letter at a time ----------

def letter_worker() -> None:
    while True:
        letter_id = letter_queue.get()
        folder = letter_dir(letter_id)
        try:
            if not folder or not folder.is_dir():
                continue
            files = original_files(folder)
            if not files:
                set_status(folder, "error", "No encuentro el archivo original.")
                continue
            set_status(folder, "processing")
            data = processing.process_letter(folder, [f.name for f in files], existing_tags())
            write_json(folder / "result.json", data)
            set_status(folder, "ready")
        except processing.ProcessingError as e:
            set_status(folder, "error", str(e))
        except Exception as e:  # a failure must not take the worker down
            set_status(folder, "error", f"Error inesperado: {e}")
        finally:
            letter_queue.task_done()


def chat_worker() -> None:
    while True:
        letter_id, question_id = chat_queue.get()
        folder = letter_dir(letter_id) if letter_id else None
        path = chat_path(folder) if folder else MEMORY_CHAT
        try:
            if letter_id and not (folder and folder.is_dir()):
                continue  # the letter was deleted while the question waited
            chat = read_chat(path)
            entry = next((e for e in chat if e.get("id") == question_id), None)
            if entry is None:
                continue
            # Only what was asked BEFORE this question counts as history
            previous = chat[:chat.index(entry)]
            if folder:
                files = original_files(folder)
                if not files:
                    continue
                answer = processing.ask_about_letter(folder, [f.name for f in files], previous, entry["question"])
                update_question(path, question_id, answer=answer, status="ready", message="")
            else:
                write_index()
                answer, ids = processing.ask_about_memory(LETTERS, previous, entry["question"], time.strftime("%Y-%m-%d"))
                cited = [i for i in dict.fromkeys(ids) if (letter_dir(i) and letter_dir(i).is_dir())]
                update_question(path, question_id, answer=answer, letters=cited, status="ready", message="")
        except processing.ProcessingError as e:
            update_question(path, question_id, status="error", message=str(e))
        except Exception as e:
            update_question(path, question_id, status="error", message=f"Error inesperado: {e}")
        finally:
            chat_queue.task_done()


def recover_pending() -> None:
    """After a restart, queue again whatever was left half done."""
    LETTERS.mkdir(exist_ok=True)
    for folder in sorted(LETTERS.iterdir()):
        status = read_json(folder / "status.json") if folder.is_dir() else None
        if status and status.get("status") in ("queued", "processing"):
            set_status(folder, "queued")
            letter_queue.put(folder.name)
        if folder.is_dir():
            for entry in read_chat(chat_path(folder)):
                if entry.get("status") == "pending":
                    chat_queue.put((folder.name, entry["id"]))
    for entry in read_chat(MEMORY_CHAT):
        if entry.get("status") == "pending":
            chat_queue.put((None, entry["id"]))


def new_letter(files: list) -> str:
    """files: [(name, bytes), ...] in tray order. All of them make up ONE single letter."""
    letter_id = time.strftime("%Y%m%d-%H%M%S") + "-" + secrets.token_hex(2)[:3]
    folder = LETTERS / letter_id
    folder.mkdir(parents=True)
    names = [Path(n).name for n, _ in files]
    for i, (name, data) in enumerate(files, 1):
        ext = Path(name).suffix.lower()
        target = f"original{ext}" if len(files) == 1 else f"original-{i:02d}{ext}"
        (folder / target).write_bytes(data)
    write_json(folder / "status.json", {
        "status": "queued", "message": "",
        "name": names[0] if len(names) == 1 else f"{names[0]} (+{len(names) - 1})",
        "files": names,
        "created": time.strftime("%Y-%m-%dT%H:%M:%S"),
    })
    letter_queue.put(letter_id)
    return letter_id


# ---------- page ----------

def fmt_uptime(seconds: float) -> str:
    m, s = divmod(int(seconds), 60)
    h, m = divmod(m, 60)
    d, h = divmod(h, 24)
    if d:
        return f"{d} d {h} h"
    if h:
        return f"{h} h {m} min"
    if m:
        return f"{m} min"
    return f"{s} s"


def backup_state() -> dict:
    """How the S3 backup is doing, for the page: off | pending | ok | stale | failed.

    tools/backup.sh writes backup-status.json on every run. "stale" covers the case where
    nothing ran at all (timer stopped, machine off for days): it looks at the last GOOD copy.
    """
    status = read_json(BACKUP_STATUS)
    if not isinstance(status, dict):
        return {"state": "pending" if BACKUP_CONFIG.exists() else "off"}
    try:
        last_ok = datetime.fromisoformat(status["last_ok"]) if status.get("last_ok") else None
        if last_ok is not None and last_ok.tzinfo is None:
            last_ok = last_ok.astimezone()
    except (ValueError, TypeError):
        last_ok = None
    hours = None if last_ok is None else int((datetime.now(timezone.utc) - last_ok).total_seconds() // 3600)
    if status.get("ok") is False:
        state = "failed"
    elif hours is None or hours >= BACKUP_STALE_HOURS:
        state = "stale"
    else:
        state = "ok"
    return {"state": state, "last_ok": status.get("last_ok"), "hours": hours,
            "reason": status.get("reason") or "", "bytes": status.get("bytes")}


def render_index() -> bytes:
    # Read on every request: editing the HTML does not require restarting the service.
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    html = html.replace("{{UPTIME}}", fmt_uptime(time.time() - STARTED))
    return html.encode()


# ---------- HTTP ----------

NO_LETTER = "No existe esa carta."


class Handler(BaseHTTPRequestHandler):
    server_version = "ElChismoso/0.6"

    def _send(self, code: int, body: bytes, ctype: str, extra=None) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code: int, data) -> None:
        self._send(code, json.dumps(data, ensure_ascii=False).encode(), "application/json; charset=utf-8",
                   {"Cache-Control": "no-store"})

    def _route(self):
        return self.path.split("?", 1)[0].rstrip("/") or "/"

    def do_GET(self):  # noqa: N802 (name imposed by http.server)
        route = self._route()
        if route == "/":
            self._send(200, render_index(), "text/html; charset=utf-8")
        elif route == "/health":
            self._json(200, {"status": "ok", "uptime_s": int(time.time() - STARTED)})
        elif route == "/api/letters":
            q = parse_qs(urlsplit(self.path).query)

            def number(name, default, high):
                try:
                    return min(max(int(q.get(name, [default])[0]), 0), high)
                except ValueError:
                    return default
            self._json(200, letters_page(number("limit", 20, 100), number("offset", 0, 10**9), q.get("tag", [""])[0]))
        elif route == "/api/backup":
            self._json(200, backup_state())
        elif route == "/api/tags":
            q = parse_qs(urlsplit(self.path).query)
            try:
                limit = min(max(int(q.get("limit", ["12"])[0]), 1), 50)
            except ValueError:
                limit = 12
            self._json(200, search_tags(q.get("q", [""])[0], limit))
        elif m := re.fullmatch(r"/api/letters/([^/]+)", route):
            folder = letter_dir(m[1])
            if not folder or not folder.is_dir():
                return self._json(404, {"error": NO_LETTER})
            self._json(200, {**letter_summary(folder), "result": read_json(folder / "result.json")})
        elif m := re.fullmatch(r"/api/letters/([^/]+)/chat", route):
            folder = letter_dir(m[1])
            if not folder or not folder.is_dir():
                return self._json(404, {"error": NO_LETTER})
            self._json(200, read_chat(chat_path(folder)))
        elif route == "/api/memory/chat":
            self._json(200, with_cited_letters(read_chat(MEMORY_CHAT)))
        elif m := re.fullmatch(r"/api/letters/([^/]+)/original", route):
            folder = letter_dir(m[1])
            files = original_files(folder) if folder and folder.is_dir() else []
            try:
                n = int(parse_qs(urlsplit(self.path).query).get("n", ["1"])[0])
            except ValueError:
                n = 1
            if not files or not 1 <= n <= len(files):
                return self._json(404, {"error": NO_LETTER})
            original = files[n - 1]
            ctype = mimetypes.guess_type(original.name)[0] or "application/octet-stream"
            self._send(200, original.read_bytes(), ctype, {"Content-Disposition": "inline"})
        else:
            self._send(404, "Aquí no hay nada que chismear.".encode(), "text/plain; charset=utf-8")

    def _read_question(self):
        """Read {"question": "..."} from the body. If anything fails it already answers the error and returns None."""
        try:
            n = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(min(n, 20000)).decode("utf-8"))
            question = str(body.get("question", "")).strip()
        except (ValueError, UnicodeDecodeError, AttributeError):
            self._json(400, {"error": "No entendí la pregunta."})
            return None
        if not question:
            self._json(400, {"error": "Escribe una pregunta."})
            return None
        if len(question) > MAX_QUESTION:
            self._json(413, {"error": f"La pregunta es muy larga (máximo {MAX_QUESTION} caracteres)."})
            return None
        return question

    def do_POST(self):  # noqa: N802
        route = self._route()
        if route == "/api/letters":
            try:
                n = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                n = 0
            # Tray: several files in a single request. Header X-Files = JSON
            # [{"name": name, "size": bytes}, ...] and body = the files glued in that order.
            # Without that header, a single file (X-Filename), as always.
            if self.headers.get("X-Files"):
                try:
                    listing = json.loads(unquote(self.headers["X-Files"]))
                    sizes = [int(f["size"]) for f in listing]
                    names = [str(f["name"]) for f in listing]
                except (ValueError, KeyError, TypeError):
                    return self._json(400, {"error": "No entendí la lista de archivos."})
            else:
                sizes, names = [n], [unquote(self.headers.get("X-Filename", ""))]
            if not names or len(names) > MAX_FILES:
                return self._json(400, {"error": f"Una carta lleva de 1 a {MAX_FILES} archivos."})
            if any(Path(x).suffix.lower() not in EXTENSIONS for x in names):
                return self._json(400, {"error": "Solo PDF o imagen (png, jpg, webp, gif)."})
            if any(x <= 0 or x > MAX_BYTES for x in sizes) or sum(sizes) != n or n > MAX_TOTAL:
                return self._json(413, {"error": "Algún archivo está vacío o pasa de 25 MB (o todos juntos pasan de 100 MB)."})
            data = [self.rfile.read(x) for x in sizes]
            self._json(201, {"id": new_letter(list(zip(names, data)))})
        elif m := re.fullmatch(r"/api/letters/([^/]+)/chat", route):
            folder = letter_dir(m[1])
            if not folder or not folder.is_dir():
                return self._json(404, {"error": NO_LETTER})
            if (read_json(folder / "status.json") or {}).get("status") != "ready" or not (folder / "result.json").exists():
                return self._json(409, {"error": "Espera a que termine de leer la carta antes de preguntarle."})
            question = self._read_question()
            if question:
                self._json(202, new_question(chat_path(folder), folder.name, question))
        elif route == "/api/memory/chat":
            if not any((f / "result.json").exists() for f in LETTERS.iterdir() if f.is_dir()):
                return self._json(409, {"error": "Todavía no me he enterado de ninguna carta. Súbeme una primero."})
            question = self._read_question()
            if question:
                self._json(202, new_question(MEMORY_CHAT, None, question))
        elif m := re.fullmatch(r"/api/letters/([^/]+)/tags", route):
            folder = letter_dir(m[1])
            if not folder or not folder.is_dir():
                return self._json(404, {"error": NO_LETTER})
            try:
                n = int(self.headers.get("Content-Length", "0"))
                tag = str(json.loads(self.rfile.read(min(n, 2000)).decode("utf-8")).get("tag", ""))
            except (ValueError, UnicodeDecodeError, AttributeError):
                return self._json(400, {"error": "No entendí la etiqueta."})
            self._json(*add_tag(folder, tag))
        elif m := re.fullmatch(r"/api/letters/([^/]+)/retry", route):
            folder = letter_dir(m[1])
            if not folder or not folder.is_dir():
                return self._json(404, {"error": NO_LETTER})
            set_status(folder, "queued")
            letter_queue.put(folder.name)
            self._json(202, {"id": folder.name})
        else:
            self._json(404, {"error": "Ruta desconocida."})

    def do_DELETE(self):  # noqa: N802
        route = self._route()
        m_chat = re.fullmatch(r"/api/letters/([^/]+)/chat", route)
        if m_chat:
            folder = letter_dir(m_chat[1])
            if not folder or not folder.is_dir():
                return self._json(404, {"error": NO_LETTER})
            with chat_lock:
                chat_path(folder).unlink(missing_ok=True)
            return self._json(200, {"cleared": folder.name})
        if route == "/api/memory/chat":
            with chat_lock:
                MEMORY_CHAT.unlink(missing_ok=True)
            return self._json(200, {"cleared": "memory"})
        m = re.fullmatch(r"/api/letters/([^/]+)", route)
        folder = letter_dir(m[1]) if m else None
        if not folder or not folder.is_dir():
            return self._json(404, {"error": NO_LETTER})
        shutil.rmtree(folder)
        self._json(200, {"deleted": folder.name})


def main() -> None:
    # Letters saved by older versions (Spanish names) are converted first, with a backup.
    legacy = processing.ROOT / "cartas" if LETTERS == DEFAULT_LETTERS else None
    for line in migrate.migrate(LETTERS, legacy):
        print(line, flush=True)
    recover_pending()
    threading.Thread(target=letter_worker, daemon=True).start()
    threading.Thread(target=chat_worker, daemon=True).start()
    httpd = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"El Chismoso escuchando en {HOST}:{PORT}", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
