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
REGLAS_PREGUNTAS = RAIZ / "reglas" / "preguntas.md"
REGLAS_MEMORIA = RAIZ / "reglas" / "memoria.md"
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


def paginas_como_imagen(carpeta: Path, archivo: str, prefijo: str = "pagina"):
    """Si el PDF es un escaneo (sin texto), lo convierte a imagenes de pagina.

    Claude lee mucho mejor las imagenes que un PDF que es solo imagen: en las
    pruebas, el mismo escaneo como JPG salia completo y como PDF salia
    'cortado'. Devuelve la lista de imagenes, o None si no hace falta.
    Si las imagenes ya existen (ya se convirtio antes) las reutiliza.
    """
    if not archivo.lower().endswith(".pdf"):
        return None
    pdf = carpeta / archivo
    hechas = sorted(p.name for p in carpeta.glob(f"{prefijo}-*.png"))
    if hechas:
        return hechas
    try:
        texto = subprocess.run(["pdftotext", "-l", "3", str(pdf), "-"], capture_output=True,
                               text=True, timeout=60).stdout
        if len(texto.strip()) >= MIN_CARACTERES_TEXTO:
            return None
        subprocess.run(["pdftoppm", "-png", "-r", "150", "-gray", "-l", str(MAX_PAGINAS), str(pdf), str(carpeta / prefijo)],
                       capture_output=True, timeout=180, check=True)
    except (OSError, subprocess.SubprocessError):
        return None  # sin poppler o PDF raro: se intenta leer el PDF tal cual
    return sorted(p.name for p in carpeta.glob(f"{prefijo}-*.png")) or None


def describir_archivos(carpeta: Path, archivos: list) -> tuple:
    """Cuenta a Claude que archivos forman la carta y como leerlos.
    Devuelve (texto, cuantas_lecturas). Una carta puede llegar en varios archivos
    (la bandeja): fotos de cada pagina, varios PDF... todos son UNA misma carta."""
    varios = len(archivos) > 1
    partes, lecturas = [], 0
    for i, a in enumerate(archivos, 1):
        paginas = paginas_como_imagen(carpeta, a, f"pagina{i:02d}" if varios else "pagina")
        if paginas:
            lecturas += len(paginas)
            partes.append(f"«{a}» es un escaneo; sus páginas están como imágenes, léelas todas en este orden: "
                          + ", ".join(paginas))
        else:
            lecturas += 1
            partes.append(f"«{a}»")
    if not varios:
        return (partes[0] if lecturas > 1 or "escaneo" in partes[0] else f"el archivo {partes[0]}"), lecturas
    texto = (f"Esta carta llegó en {len(archivos)} archivos. Son partes de UNA misma carta, "
             "en este orden (no son cartas distintas):\n")
    texto += "\n".join(f"{i}. {p}" for i, p in enumerate(partes, 1))
    return texto, lecturas


def _turnos(lecturas: int) -> int:
    return min(40, max(10, 2 * lecturas))


def procesar(carpeta: Path, archivos: list, etiquetas_existentes: list) -> dict:
    texto, lecturas = describir_archivos(carpeta, archivos)
    prompt = f"Procesa la carta de esta carpeta siguiendo tus reglas. Archivos: {texto}"
    if etiquetas_existentes:
        prompt += "\nEtiquetas que ya existen (reutilízalas si encajan): " + ", ".join(etiquetas_existentes) + "."
    return _llamar_claude(prompt, carpeta, ESQUEMA, max_turnos=_turnos(lecturas))


ESQUEMA_RESPUESTA = {
    "type": "object",
    "properties": {
        "respuesta": {"type": "string", "description": "Respuesta en espanol, en texto plano (sin Markdown: nada de asteriscos ni almohadillas)"},
    },
    "required": ["respuesta"],
    "additionalProperties": False,
}

MAX_HISTORIAL = 10  # ultimas preguntas que se le recuerdan a Claude


def preguntar(carpeta: Path, archivos: list, historial: list, pregunta: str) -> str:
    """Responde una pregunta de la persona sobre una carta ya analizada."""
    donde, lecturas = describir_archivos(carpeta, archivos)
    # Las instrucciones de fondo (de donde sacar la respuesta, tono, seguridad) viven
    # en reglas/preguntas.md; aqui solo va lo que cambia en cada pregunta.
    prompt = f"La persona quiere saber más sobre la carta de esta carpeta: {donde}."
    previas = [h for h in historial if h.get("estado") == "listo"][-MAX_HISTORIAL:]
    if previas:
        prompt += "\n\nConversación anterior sobre esta carta:"
        for h in previas:
            prompt += f"\nPersona: {h['pregunta']}\nTú: {h['respuesta']}"
    prompt += f"\n\nPregunta nueva de la persona: {pregunta}"
    datos = _llamar_claude(prompt, carpeta, ESQUEMA_RESPUESTA, REGLAS_PREGUNTAS, _turnos(lecturas))
    respuesta = str(datos.get("respuesta", "")).strip()
    if not respuesta:
        raise ErrorProcesando("Claude no escribió ninguna respuesta.")
    return respuesta


ESQUEMA_MEMORIA = {
    "type": "object",
    "properties": {
        "respuesta": {"type": "string", "description": "Respuesta en espanol, en texto plano (sin Markdown: nada de asteriscos ni almohadillas)"},
        "cartas": {"type": "array", "items": {"type": "string"},
                   "description": "ids de las cartas que usaste o recomiendas (vacio si ninguna)"},
    },
    "required": ["respuesta", "cartas"],
    "additionalProperties": False,
}

MAX_TURNOS_MEMORIA = 30  # leer varias cartas lleva mas pasos que una sola


def preguntar_memoria(raiz: Path, historial: list, pregunta: str, hoy: str) -> tuple:
    """Responde una pregunta sobre el conjunto de cartas. `raiz` es la carpeta cartas/
    (con _indice.json dentro). Devuelve (respuesta, ids_de_cartas_citadas)."""
    # Las instrucciones de fondo (como buscar, tags, tono, seguridad) viven en reglas/memoria.md;
    # aqui solo va lo que cambia en cada pregunta.
    prompt = f"Hoy es {hoy}. Tu memoria (todas las cartas) está en esta carpeta; empieza por _indice.json."
    previas = [h for h in historial if h.get("estado") == "listo"][-MAX_HISTORIAL:]
    if previas:
        prompt += "\n\nConversación anterior:"
        for h in previas:
            prompt += f"\nPersona: {h['pregunta']}\nTú: {h['respuesta']}"
    prompt += f"\n\nPregunta nueva de la persona: {pregunta}"
    datos = _llamar_claude(prompt, raiz, ESQUEMA_MEMORIA, REGLAS_MEMORIA, MAX_TURNOS_MEMORIA)
    respuesta = str(datos.get("respuesta", "")).strip()
    if not respuesta:
        raise ErrorProcesando("Claude no escribió ninguna respuesta.")
    ids = [i for i in datos.get("cartas", []) if isinstance(i, str)]
    return respuesta, ids


def _llamar_claude(prompt: str, carpeta: Path, esquema: dict, reglas: Path = REGLAS, max_turnos: int = 10) -> dict:
    """Ejecuta `claude -p` en la carpeta de la carta y devuelve el JSON validado por esquema."""
    cmd = [
        CLAUDE, "-p", prompt,
        "--tools", "Read",
        "--max-turns", str(max_turnos),
        "--output-format", "json",
        "--json-schema", json.dumps(esquema),
        "--append-system-prompt-file", str(reglas),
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
