"""One-time migration of saved letters from the old Spanish names to the English ones.

Runs at server start. It does nothing when everything is already migrated, so it
is safe to run any number of times. Before touching anything it makes a full
copy of the letters folder next to it (`cartas.bak-<timestamp>`).

What changes (content is kept as it was):
  folder cartas/            -> letters/
  estado.json               -> status.json   (keys and values translated)
  resultado.json            -> result.json   (keys, nested keys and urgency translated)
  chat.json                 -> chat.json     (keys and status translated)
  _memoria.json             -> _memory.json  (same as chat.json)
  _indice.json              -> removed (it is rebuilt before every memory question)
  pagina-N.png / paginaNN-N.png -> page-N.png / pageNN-N.png
"""
import json
import shutil
import time
from pathlib import Path

STATUS_KEYS = {"estado": "status", "mensaje": "message", "nombre": "name", "archivos": "files", "creado": "created"}
STATUS_VALUES = {"en_cola": "queued", "procesando": "processing", "listo": "ready", "error": "error"}

RESULT_KEYS = {
    "titulo": "title", "remitente": "sender", "tipo": "type", "fecha_carta": "letter_date",
    "urgencia": "urgency", "resumen": "summary", "puntos_clave": "key_points", "plazos": "deadlines",
    "montos": "amounts", "acciones": "actions", "etiquetas": "tags", "traduccion": "translation",
}
URGENCY_VALUES = {"alta": "high", "media": "medium", "baja": "low"}
DEADLINE_KEYS = {"fecha": "date", "descripcion": "description"}
AMOUNT_KEYS = {"importe": "amount", "descripcion": "description"}

CHAT_KEYS = {"pregunta": "question", "respuesta": "answer", "estado": "status", "mensaje": "message",
             "fecha": "date", "cartas": "letters"}
CHAT_VALUES = {"pendiente": "pending", "listo": "ready", "error": "error"}


def _rename_keys(obj: dict, keys: dict) -> dict:
    return {keys.get(k, k): v for k, v in obj.items()}


def convert_status(old: dict) -> dict:
    new = _rename_keys(old, STATUS_KEYS)
    new["status"] = STATUS_VALUES.get(new.get("status"), new.get("status"))
    return new


def convert_result(old: dict) -> dict:
    new = _rename_keys(old, RESULT_KEYS)
    new["urgency"] = URGENCY_VALUES.get(new.get("urgency"), new.get("urgency"))
    new["deadlines"] = [_rename_keys(d, DEADLINE_KEYS) for d in new.get("deadlines", [])]
    new["amounts"] = [_rename_keys(a, AMOUNT_KEYS) for a in new.get("amounts", [])]
    return new


def convert_chat(old: list) -> list:
    out = []
    for entry in old:
        new = _rename_keys(entry, CHAT_KEYS)
        new["status"] = CHAT_VALUES.get(new.get("status"), new.get("status"))
        out.append(new)
    return out


def _convert_file(old_path: Path, new_path: Path, convert) -> bool:
    """Write the converted copy atomically, then remove the old file. True if it migrated."""
    if not old_path.exists():
        return False
    if not new_path.exists():  # if the new one exists, a previous run already wrote it
        data = json.loads(old_path.read_text(encoding="utf-8"))
        tmp = new_path.with_suffix(new_path.suffix + ".tmp")
        tmp.write_text(json.dumps(convert(data), ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(new_path)
    old_path.unlink()
    return True


def _letter_needs_migration(folder: Path) -> bool:
    return any((folder / n).exists() for n in ("estado.json", "resultado.json")) or any(folder.glob("pagina*.png"))


def _migrate_letter(folder: Path) -> None:
    _convert_file(folder / "estado.json", folder / "status.json", convert_status)
    _convert_file(folder / "resultado.json", folder / "result.json", convert_result)
    chat_old = folder / "chat.json"
    if chat_old.exists():
        # chat.json keeps its name: convert in place only if it still has the old keys
        data = json.loads(chat_old.read_text(encoding="utf-8"))
        if isinstance(data, list) and any("pregunta" in e for e in data):
            tmp = chat_old.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(convert_chat(data), ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(chat_old)
    for page in folder.glob("pagina*.png"):
        page.rename(folder / ("page" + page.name[len("pagina"):]))


def migrate(letters: Path, legacy) -> list:
    """Bring saved data to the current names. `legacy` is the old `cartas/` folder
    (only used when `letters` does not exist yet; None when the folder is custom).
    Returns a list of log lines."""
    log = []
    source = letters if letters.exists() else (legacy if legacy and legacy.exists() else None)
    if source is None:
        return log
    folders = [p for p in source.iterdir() if p.is_dir()]
    needs = source is legacy or any(_letter_needs_migration(f) for f in folders) \
        or (source / "_memoria.json").exists() or (source / "_indice.json").exists()
    if not needs:
        return log

    backup = source.parent / f"{source.name}.bak-{time.strftime('%Y%m%d-%H%M%S')}"
    shutil.copytree(source, backup)
    log.append(f"backup of the saved letters: {backup}")

    if source is legacy:
        legacy.rename(letters)
        log.append(f"renamed folder {legacy.name}/ -> {letters.name}/")
    for folder in sorted(p for p in letters.iterdir() if p.is_dir()):
        if _letter_needs_migration(folder):
            _migrate_letter(folder)
            log.append(f"migrated letter {folder.name}")
    _convert_file(letters / "_memoria.json", letters / "_memory.json", convert_chat)
    (letters / "_indice.json").unlink(missing_ok=True)
    return log
