#!/usr/bin/env python3
"""Generates fake letters (only the json files, no PDFs) to test the app with a big library.

Usage:  python3 tools/make_dummy_letters.py <letters-folder> [count]
Then:   CHISMOSO_LETTERS=<letters-folder> CHISMOSO_PORT=8099 python3 app/server.py

Everything is invented. Never point it at your real letters folder.
"""
import json
import random
import sys
from datetime import datetime, timedelta
from pathlib import Path

SENDERS = [("Finanzamt Musterstadt", "finanzamt", "impuestos"), ("Krankenkasse Beispiel", "krankenkasse", "seguro-medico"),
           ("Stadtwerke Beispielstadt", "stadtwerke", "factura"), ("Hausverwaltung Beispiel", "hausverwaltung", "alquiler"),
           ("Beitragsservice Musterland", "beitragsservice", "recordatorio-de-pago"), ("Ausländerbehörde Muster", "auslaenderbehoerde", "permiso"),
           ("Jobcenter Beispiel", "jobcenter", "ayudas"), ("Telekom Muster", "telekom", "internet")]
URGENCIES = ["high", "medium", "low"]


def main() -> None:
    dest = Path(sys.argv[1])
    count = int(sys.argv[2]) if len(sys.argv) > 2 else 100
    rng = random.Random(42)
    dest.mkdir(parents=True, exist_ok=True)
    start = datetime(2026, 1, 1, 8, 0, 0)
    for i in range(count):
        created = start + timedelta(hours=3 * i)
        letter_id = f"{created:%Y%m%d-%H%M%S}-{rng.randrange(4096):03x}"
        folder = dest / letter_id
        folder.mkdir(exist_ok=True)
        sender, tag_sender, tag_topic = rng.choice(SENDERS)
        files = [f"carta-{i + 1}.pdf"] if rng.random() < .8 else [f"carta-{i + 1}-p{n}.jpg" for n in (1, 2, 3)]
        status = "ready"
        if i >= count - 2:
            status = "queued" if i == count - 1 else "error"
        (folder / "status.json").write_text(json.dumps({
            "status": status, "message": "Error de mentira" if status == "error" else "",
            "name": files[0], "files": files, "created": created.isoformat(timespec="seconds")}, ensure_ascii=False, indent=2))
        if status != "ready":
            continue
        deadline = created + timedelta(days=rng.randrange(3, 40))
        amount = f"{rng.randrange(20, 900)},{rng.randrange(100):02d} EUR"
        (folder / "result.json").write_text(json.dumps({
            "title": f"Carta {i + 1} - {sender}",
            "sender": sender, "type": "aviso", "letter_date": f"{created:%Y-%m-%d}",
            "urgency": rng.choice(URGENCIES),
            "summary": f"Carta inventada número {i + 1} de {sender}. Te piden pagar {amount} antes del {deadline:%d/%m/%Y}.",
            "key_points": ["Punto uno inventado.", "Punto dos inventado."],
            "deadlines": [{"date": f"{deadline:%Y-%m-%d}", "description": "Pagar"}],
            "amounts": [{"amount": amount, "description": "Importe"}],
            "actions": ["Pagar a tiempo."],
            "tags": sorted({tag_sender, tag_topic, rng.choice(["importante", "casa", "dinero", "salud", "trabajo"]),
                            f"asunto-{rng.randrange(150)}"}),   # lots of different tags, to test the tag search
            "translation": "Traducción inventada. " * 20,
        }, ensure_ascii=False, indent=2))
        (folder / "original.pdf").write_bytes(b"%PDF-1.4 dummy\n")
    print(f"{count} fake letters in {dest}")


if __name__ == "__main__":
    main()
