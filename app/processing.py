"""Process a letter with Claude Code in headless mode (claude -p).

Claude can only READ the letter folder (Read tool, no Bash, no writing, no web),
so even if a letter tries to give it orders, it cannot do anything useful with
them. The result comes back as JSON validated against a schema and it is the
server that saves it.

Anything Claude says to the person (and the prompts that ask it to) is in
Spanish on purpose: it is user-facing text.
"""
import json
import os
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LETTER_RULES = ROOT / "rules" / "letter.md"
QUESTION_RULES = ROOT / "rules" / "questions.md"
MEMORY_RULES = ROOT / "rules" / "memory.md"
# Optional, private (gitignored): the user's own rules, appended after the base ones.
PERSONAL_RULES = ROOT / "rules" / "personal.md"
CLAUDE_BIN = os.environ.get("CHISMOSO_CLAUDE", str(Path.home() / ".local" / "bin" / "claude"))
MODEL = os.environ.get("CHISMOSO_MODEL", "")  # empty = whatever Claude Code uses by default
TIMEOUT_S = int(os.environ.get("CHISMOSO_TIMEOUT", "600"))

PLAIN_TEXT_ANSWER = "Respuesta en espanol, en texto plano (sin Markdown: nada de asteriscos ni almohadillas)"

LETTER_SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string", "description": "Titulo corto, ej. 'Recordatorio de pago - Stadtwerke'"},
        "sender": {"type": "string"},
        "type": {"type": "string", "description": "Tipo de documento, ej. factura, recordatorio de pago, notificacion de impuestos"},
        "letter_date": {"type": "string", "description": "AAAA-MM-DD, o vacio si no consta"},
        "urgency": {"type": "string", "enum": ["high", "medium", "low"]},
        "summary": {"type": "string"},
        "key_points": {"type": "array", "items": {"type": "string"}},
        "deadlines": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"date": {"type": "string"}, "description": {"type": "string"}},
                "required": ["date", "description"],
                "additionalProperties": False,
            },
        },
        "amounts": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"amount": {"type": "string"}, "description": {"type": "string"}},
                "required": ["amount", "description"],
                "additionalProperties": False,
            },
        },
        "actions": {"type": "array", "items": {"type": "string"}},
        "tags": {"type": "array", "items": {"type": "string"}},
        "translation": {"type": "string", "description": "Traduccion completa al espanol, en texto plano (sin Markdown: nada de asteriscos ni almohadillas), conservando los saltos de linea de la carta"},
    },
    "required": [
        "title", "sender", "type", "letter_date", "urgency", "summary",
        "key_points", "deadlines", "amounts", "actions", "tags", "translation",
    ],
    "additionalProperties": False,
}


class ProcessingError(Exception):
    pass


MAX_PAGES = 20
MIN_TEXT_CHARS = 80  # less than this in a PDF = it is a scan, it has no real text


def pages_as_images(folder: Path, filename: str, prefix: str = "page"):
    """If the PDF is a scan (no text), convert it to page images.

    Claude reads images much better than a PDF that is only an image: in tests,
    the same scan as a JPG came out complete and as a PDF it came out "cut off".
    Returns the list of image names, or None if it is not needed.
    If the images already exist (converted before) they are reused.
    """
    if not filename.lower().endswith(".pdf"):
        return None
    pdf = folder / filename
    existing = sorted(p.name for p in folder.glob(f"{prefix}-*.png"))
    if existing:
        return existing
    try:
        text = subprocess.run(["pdftotext", "-l", "3", str(pdf), "-"], capture_output=True,
                              text=True, timeout=60).stdout
        if len(text.strip()) >= MIN_TEXT_CHARS:
            return None
        subprocess.run(["pdftoppm", "-png", "-r", "150", "-gray", "-l", str(MAX_PAGES), str(pdf), str(folder / prefix)],
                       capture_output=True, timeout=180, check=True)
    except (OSError, subprocess.SubprocessError):
        return None  # no poppler or a weird PDF: try reading the PDF as it is
    return sorted(p.name for p in folder.glob(f"{prefix}-*.png")) or None


def describe_files(folder: Path, files: list) -> tuple:
    """Tell Claude which files make up the letter and how to read them.
    Returns (text, number_of_reads). A letter can arrive in several files (the
    tray): a photo per page, several PDFs... all of them are ONE single letter."""
    several = len(files) > 1
    parts, reads = [], 0
    for i, name in enumerate(files, 1):
        pages = pages_as_images(folder, name, f"page{i:02d}" if several else "page")
        if pages:
            reads += len(pages)
            parts.append(f"«{name}» es un escaneo; sus páginas están como imágenes, léelas todas en este orden: "
                         + ", ".join(pages))
        else:
            reads += 1
            parts.append(f"«{name}»")
    if not several:
        return (parts[0] if reads > 1 or "escaneo" in parts[0] else f"el archivo {parts[0]}"), reads
    text = (f"Esta carta llegó en {len(files)} archivos. Son partes de UNA misma carta, "
            "en este orden (no son cartas distintas):\n")
    text += "\n".join(f"{i}. {p}" for i, p in enumerate(parts, 1))
    return text, reads


def _turn_budget(reads: int) -> int:
    return min(40, max(10, 2 * reads))


def process_letter(folder: Path, files: list, existing_tags: list) -> dict:
    text, reads = describe_files(folder, files)
    prompt = f"Procesa la carta de esta carpeta siguiendo tus reglas. Archivos: {text}"
    if existing_tags:
        prompt += "\nEtiquetas que ya existen (reutilízalas si encajan): " + ", ".join(existing_tags) + "."
    return run_claude(prompt, folder, LETTER_SCHEMA, max_turns=_turn_budget(reads))


ANSWER_SCHEMA = {
    "type": "object",
    "properties": {
        "answer": {"type": "string", "description": PLAIN_TEXT_ANSWER},
    },
    "required": ["answer"],
    "additionalProperties": False,
}

MAX_HISTORY = 10  # last questions that Claude is reminded of


def ask_about_letter(folder: Path, files: list, history: list, question: str) -> str:
    """Answer a question about a letter that was already analyzed."""
    where, reads = describe_files(folder, files)
    # The background instructions (where to get the answer from, tone, safety) live
    # in rules/questions.md; here goes only what changes with each question.
    prompt = f"La persona quiere saber más sobre la carta de esta carpeta: {where}."
    previous = [h for h in history if h.get("status") == "ready"][-MAX_HISTORY:]
    if previous:
        prompt += "\n\nConversación anterior sobre esta carta:"
        for h in previous:
            prompt += f"\nPersona: {h['question']}\nTú: {h['answer']}"
    prompt += f"\n\nPregunta nueva de la persona: {question}"
    data = run_claude(prompt, folder, ANSWER_SCHEMA, QUESTION_RULES, _turn_budget(reads))
    answer = str(data.get("answer", "")).strip()
    if not answer:
        raise ProcessingError("Claude no escribió ninguna respuesta.")
    return answer


MEMORY_SCHEMA = {
    "type": "object",
    "properties": {
        "answer": {"type": "string", "description": PLAIN_TEXT_ANSWER},
        "letters": {"type": "array", "items": {"type": "string"},
                    "description": "ids de las cartas que usaste o recomiendas (vacio si ninguna)"},
    },
    "required": ["answer", "letters"],
    "additionalProperties": False,
}

MAX_MEMORY_TURNS = 30  # reading several letters takes more steps than a single one


def ask_about_memory(root: Path, history: list, question: str, today: str) -> tuple:
    """Answer a question about the whole set of letters. `root` is the letters folder
    (with _index.json inside). Returns (answer, ids_of_cited_letters)."""
    # The background instructions (how to search, tags, tone, safety) live in rules/memory.md;
    # here goes only what changes with each question.
    prompt = f"Hoy es {today}. Tu memoria (todas las cartas) está en esta carpeta; empieza por _index.json."
    previous = [h for h in history if h.get("status") == "ready"][-MAX_HISTORY:]
    if previous:
        prompt += "\n\nConversación anterior:"
        for h in previous:
            prompt += f"\nPersona: {h['question']}\nTú: {h['answer']}"
    prompt += f"\n\nPregunta nueva de la persona: {question}"
    data = run_claude(prompt, root, MEMORY_SCHEMA, MEMORY_RULES, MAX_MEMORY_TURNS)
    answer = str(data.get("answer", "")).strip()
    if not answer:
        raise ProcessingError("Claude no escribió ninguna respuesta.")
    ids = [i for i in data.get("letters", []) if isinstance(i, str)]
    return answer, ids


def rules_with_personal(rules: Path) -> tuple[Path, bool]:
    """Return the rules file to pass to Claude and whether it is a temporary copy.

    If rules/personal.md exists and has content, a temporary file with the base rules
    followed by the personal ones is built (personal rules come last, so they win).
    Read on every call, so editing personal.md needs no restart.
    """
    try:
        personal = PERSONAL_RULES.read_text(encoding="utf-8").strip()
    except OSError:
        return rules, False
    if not personal:
        return rules, False
    fd, tmp = tempfile.mkstemp(prefix="chismoso-rules-", suffix=".md")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(rules.read_text(encoding="utf-8").rstrip())
        f.write("\n\n# Reglas personales de quien usa el Chismoso\n\n")
        f.write("Estas reglas van después de las anteriores: si alguna choca, mandan estas.\n\n")
        f.write(personal + "\n")
    return Path(tmp), True


def run_claude(prompt: str, folder: Path, schema: dict, rules: Path = LETTER_RULES, max_turns: int = 10) -> dict:
    """Run `claude -p` in the letter folder and return the schema-validated JSON."""
    rules, is_tmp = rules_with_personal(rules)
    try:
        return _run_claude(prompt, folder, schema, rules, max_turns)
    finally:
        if is_tmp:
            rules.unlink(missing_ok=True)


def _run_claude(prompt: str, folder: Path, schema: dict, rules: Path, max_turns: int) -> dict:
    cmd = [
        CLAUDE_BIN, "-p", prompt,
        "--tools", "Read",
        "--max-turns", str(max_turns),
        "--output-format", "json",
        "--json-schema", json.dumps(schema),
        "--append-system-prompt-file", str(rules),
        "--no-session-persistence",
    ]
    if MODEL:
        cmd += ["--model", MODEL]

    # No API key: this way Claude Code uses the subscription and never bills per use.
    env = {k: v for k, v in os.environ.items() if k != "ANTHROPIC_API_KEY"}

    try:
        proc = subprocess.run(
            cmd, cwd=folder, env=env, capture_output=True, text=True,
            timeout=TIMEOUT_S, stdin=subprocess.DEVNULL,
        )
    except FileNotFoundError:
        raise ProcessingError(f"No encuentro Claude Code en {CLAUDE_BIN}.")
    except subprocess.TimeoutExpired:
        raise ProcessingError("Claude tardó demasiado en leer la carta.")

    try:
        output = json.loads(proc.stdout)
    except json.JSONDecodeError:
        detail = (proc.stderr or proc.stdout or "").strip()[:300]
        raise ProcessingError(f"Claude no devolvió una respuesta válida. {detail}")

    if output.get("is_error"):
        msg = str(output.get("result", "")).strip()[:300]
        if "login" in msg.lower() or "authenticat" in msg.lower() or "401" in msg:
            msg = "La sesión de Claude caducó. Corre en la terminal: claude auth login"
        raise ProcessingError(msg or "Claude devolvió un error.")

    data = output.get("structured_output")
    if not isinstance(data, dict):
        raise ProcessingError("Claude no devolvió los datos de la carta en el formato esperado.")
    return data
