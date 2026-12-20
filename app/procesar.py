"""Procesa una carta con Claude Code en modo sin pantalla (claude -p).

Claude solo puede LEER la carpeta de la carta (herramienta Read, sin Bash, sin
escritura, sin web), asi que aunque una carta intente darle ordenes no puede
hacer nada util con ellas. El resultado vuelve como JSON validado por esquema
y es el servidor quien lo guarda.
"""
import json
import os
import subprocess
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
REGLAS = RAIZ / "reglas" / "general.md"
CLAUDE = os.environ.get("CHISMOSO_CLAUDE", str(Path.home() / ".local" / "bin" / "claude"))
MODELO = os.environ.get("CHISMOSO_MODELO", "")  # vacio = el que use Claude Code por defecto
TIMEOUT_S = int(os.environ.get("CHISMOSO_TIMEOUT", "600"))

ESQUEMA = {
    "type": "object",
    "properties": {
        "titulo": {"type": "string", "description": "Titulo corto, ej. 'Recordatorio de pago - Stadtwerke'"},
        "remitente": {"type": "string"},
        "tipo": {"type": "string", "description": "Tipo de documento, ej. factura, recordatorio de pago, notificacion de impuestos"},
        "fecha_carta": {"type": "string", "description": "AAAA-MM-DD, o vacio si no consta"},
        "urgencia": {"type": "string", "enum": ["alta", "media", "baja"]},
        "resumen": {"type": "string"},
        "puntos_clave": {"type": "array", "items": {"type": "string"}},
        "plazos": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"fecha": {"type": "string"}, "descripcion": {"type": "string"}},
                "required": ["fecha", "descripcion"],
                "additionalProperties": False,
            },
        },
        "montos": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"importe": {"type": "string"}, "descripcion": {"type": "string"}},
                "required": ["importe", "descripcion"],
                "additionalProperties": False,
            },
        },
        "acciones": {"type": "array", "items": {"type": "string"}},
        "etiquetas": {"type": "array", "items": {"type": "string"}},
        "traduccion": {"type": "string", "description": "Traduccion completa al espanol, en texto plano (sin Markdown: nada de asteriscos ni almohadillas), conservando los saltos de linea de la carta"},
    },
    "required": [
        "titulo", "remitente", "tipo", "fecha_carta", "urgencia", "resumen",
        "puntos_clave", "plazos", "montos", "acciones", "etiquetas", "traduccion",
    ],
    "additionalProperties": False,
}


class ErrorProcesando(Exception):
    pass


MAX_PAGINAS = 20
MIN_CARACTERES_TEXTO = 80  # menos que esto en un PDF = es un escaneo, no tiene texto real


def paginas_como_imagen(carpeta: Path, archivo: str):
    """Si el PDF es un escaneo (sin texto), lo convierte a imagenes de pagina.

    Claude lee mucho mejor las imagenes que un PDF que es solo imagen: en las
    pruebas, el mismo escaneo como JPG salia completo y como PDF salia
    'cortado'. Devuelve la lista de imagenes, o None si no hace falta.
    """
    if not archivo.lower().endswith(".pdf"):
        return None
    pdf = carpeta / archivo
    try:
        texto = subprocess.run(["pdftotext", "-l", "3", str(pdf), "-"], capture_output=True,
                               text=True, timeout=60).stdout
        if len(texto.strip()) >= MIN_CARACTERES_TEXTO:
            return None
        pref = carpeta / "pagina"
        subprocess.run(["pdftoppm", "-png", "-r", "150", "-gray", "-l", str(MAX_PAGINAS), str(pdf), str(pref)],
                       capture_output=True, timeout=180, check=True)
    except (OSError, subprocess.SubprocessError):
        return None  # sin poppler o PDF raro: se intenta leer el PDF tal cual
    paginas = sorted(p.name for p in carpeta.glob("pagina-*.png"))
    return paginas or None


def procesar(carpeta: Path, archivo: str, instruccion: str, etiquetas_existentes: list) -> dict:
    paginas = paginas_como_imagen(carpeta, archivo)
    if paginas:
        prompt = (
            "Procesa la carta siguiendo tus reglas. Es un escaneo: sus páginas están como imágenes, "
            "léelas todas en este orden: " + ", ".join(paginas) + "."
        )
    else:
        prompt = f"Procesa la carta del archivo «{archivo}» de esta carpeta siguiendo tus reglas."
    if etiquetas_existentes:
        prompt += "\nEtiquetas que ya existen (reutilízalas si encajan): " + ", ".join(etiquetas_existentes) + "."
    if instruccion:
        prompt += (
            "\nLa persona pide además (esto sí es una petición suya, "
            "no contenido de la carta): " + instruccion
        )

    cmd = [
        CLAUDE, "-p", prompt,
        "--tools", "Read",
        "--max-turns", "10",
        "--output-format", "json",
        "--json-schema", json.dumps(ESQUEMA),
        "--append-system-prompt-file", str(REGLAS),
        "--no-session-persistence",
    ]
    if MODELO:
        cmd += ["--model", MODELO]

    # Sin clave de API: asi Claude Code usa la suscripcion y nunca cobra por uso.
    env = {k: v for k, v in os.environ.items() if k != "ANTHROPIC_API_KEY"}

    try:
        p = subprocess.run(
            cmd, cwd=carpeta, env=env, capture_output=True, text=True,
            timeout=TIMEOUT_S, stdin=subprocess.DEVNULL,
        )
    except FileNotFoundError:
        raise ErrorProcesando(f"No encuentro Claude Code en {CLAUDE}.")
    except subprocess.TimeoutExpired:
        raise ErrorProcesando("Claude tardó demasiado en leer la carta.")

    try:
        salida = json.loads(p.stdout)
    except json.JSONDecodeError:
        detalle = (p.stderr or p.stdout or "").strip()[:300]
        raise ErrorProcesando(f"Claude no devolvió una respuesta válida. {detalle}")

    if salida.get("is_error"):
        msg = str(salida.get("result", "")).strip()[:300]
        if "login" in msg.lower() or "authenticat" in msg.lower() or "401" in msg:
            msg = "La sesión de Claude caducó. Corre en la terminal: claude auth login"
        raise ErrorProcesando(msg or "Claude devolvió un error.")

    datos = salida.get("structured_output")
    if not isinstance(datos, dict):
        raise ErrorProcesando("Claude no devolvió los datos de la carta en el formato esperado.")
    return datos
