#!/usr/bin/env python3
"""El Chismoso - servidor web.

Sirve la pagina, recibe cartas (PDF o imagen), las manda a Claude Code para que
las lea segun reglas/general.md y guarda el resultado en cartas/<id>/.
Solo usa la libreria estandar de Python.

Variables de entorno:
  CHISMOSO_HOST  (por defecto 0.0.0.0, accesible desde la red local)
  CHISMOSO_PORT  (por defecto 8080; el servicio systemd usa 80)
  Ver tambien app/procesar.py (CHISMOSO_CLAUDE, CHISMOSO_MODELO, CHISMOSO_TIMEOUT).
"""
import json
import mimetypes
import os
import queue
import re
import secrets
import shutil
import socket
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
import procesar  # noqa: E402

HOST = os.environ.get("CHISMOSO_HOST", "0.0.0.0")
PORT = int(os.environ.get("CHISMOSO_PORT", "8080"))
STARTED = time.time()
STATIC = Path(__file__).resolve().parent / "static"
CARTAS = Path(os.environ.get("CHISMOSO_CARTAS", procesar.RAIZ / "cartas"))
MAX_BYTES = 25 * 1024 * 1024        # por archivo
MAX_ARCHIVOS = 20                   # por carta (la bandeja)
MAX_TOTAL = 100 * 1024 * 1024       # todos los archivos de una carta juntos
EXTENSIONES = {".pdf", ".png", ".jpg", ".jpeg", ".webp", ".gif"}
ID_RE = re.compile(r"^\d{8}-\d{6}-[0-9a-f]{3}$")

cola: "queue.Queue[str]" = queue.Queue()
# Preguntas sobre una carta: cola y trabajador propios, para que una pregunta
# no espere detras de cartas largas. Entre ellas, una a la vez.
cola_chat: "queue.Queue[tuple]" = queue.Queue()
candado_chat = threading.Lock()
MAX_PREGUNTA = 2000
# Archivos (no carpetas) dentro de cartas/: los listados de cartas solo miran carpetas.
CHAT_MEMORIA = CARTAS / "_memoria.json"   # historial de preguntas sobre TODAS las cartas
INDICE = CARTAS / "_indice.json"          # ficha de cada carta, para que Claude localice rapido


# ---------- almacenamiento ----------

def escribir_json(ruta: Path, datos: dict) -> None:
    tmp = ruta.with_suffix(ruta.suffix + ".tmp")
    tmp.write_text(json.dumps(datos, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(ruta)


def leer_json(ruta: Path):
    try:
        return json.loads(ruta.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def carpeta(id_: str):
    return CARTAS / id_ if ID_RE.match(id_) else None


def archivos_originales(c: Path) -> list:
    """Los archivos de la carta, en orden: original.pdf (uno solo) u original-01.jpg, original-02.pdf…"""
    return sorted(p for p in c.glob("original*.*") if p.is_file())


def archivo_original(c: Path):
    return next(iter(archivos_originales(c)), None)


def etiquetas_existentes() -> list:
    vistas = set()
    for c in CARTAS.iterdir():
        r = leer_json(c / "resultado.json") if c.is_dir() else None
        if r:
            vistas.update(r.get("etiquetas", []))
    return sorted(vistas)


def resumen_carta(c: Path) -> dict:
    est = leer_json(c / "estado.json") or {}
    res = leer_json(c / "resultado.json") or {}
    return {
        "id": c.name,
        "estado": est.get("estado", "error"),
        "mensaje": est.get("mensaje", ""),
        "nombre": est.get("nombre", ""),
        "archivos": est.get("archivos") or [est.get("nombre", "")],
        "creado": est.get("creado", ""),
        "titulo": res.get("titulo", ""),
        "remitente": res.get("remitente", ""),
        "tipo": res.get("tipo", ""),
        "fecha_carta": res.get("fecha_carta", ""),
        "urgencia": res.get("urgencia", ""),
        "resumen": res.get("resumen", ""),
        "etiquetas": res.get("etiquetas", []),
    }


def chat_de(c: Path) -> Path:
    return c / "chat.json"


def leer_chat(ruta: Path) -> list:
    datos = leer_json(ruta)
    return datos if isinstance(datos, list) else []


def nueva_pregunta(ruta: Path, id_carta, pregunta: str) -> dict:
    """Anota la pregunta como pendiente y la encola. id_carta=None: pregunta sobre toda la memoria."""
    entrada = {
        "id": secrets.token_hex(4), "pregunta": pregunta, "respuesta": "",
        "estado": "pendiente", "mensaje": "", "fecha": time.strftime("%Y-%m-%dT%H:%M:%S"),
    }
    with candado_chat:
        chat = leer_chat(ruta)
        chat.append(entrada)
        escribir_json(ruta, chat)
    cola_chat.put((id_carta, entrada["id"]))
    return entrada


def actualizar_pregunta(ruta: Path, qid: str, **campos) -> None:
    with candado_chat:
        if not ruta.parent.is_dir():
            return  # borraron la carta mientras Claude respondia
        chat = leer_chat(ruta)
        encontrada = [e for e in chat if e.get("id") == qid]
        if not encontrada:
            return  # vaciaron el historial mientras tanto
        encontrada[0].update(campos)
        escribir_json(ruta, chat)


def escribir_indice() -> int:
    """Una ficha por carta lista, para que Claude localice rapido las que importan
    (por etiqueta, remitente, fecha...) sin abrirlas todas. Devuelve cuantas hay."""
    fichas = []
    for c in sorted(CARTAS.iterdir()):
        if not c.is_dir():
            continue
        est = leer_json(c / "estado.json") or {}
        r = leer_json(c / "resultado.json")
        if est.get("estado") != "listo" or not r:
            continue
        fichas.append({
            "id": c.name, "archivo": est.get("nombre", ""), "subida": est.get("creado", ""),
            **{k: r.get(k) for k in ("titulo", "remitente", "tipo", "fecha_carta", "urgencia", "etiquetas",
                                      "resumen", "plazos", "montos", "acciones")},
        })
    escribir_json(INDICE, fichas)
    return len(fichas)


def cambiar_estado(c: Path, estado: str, mensaje: str = "") -> None:
    est = leer_json(c / "estado.json") or {}
    est.update({"estado": estado, "mensaje": mensaje})
    escribir_json(c / "estado.json", est)


# ---------- trabajador: una carta a la vez ----------

def trabajador() -> None:
    while True:
        id_ = cola.get()
        c = carpeta(id_)
        try:
            if not c or not c.is_dir():
                continue
            est = leer_json(c / "estado.json") or {}
            origs = archivos_originales(c)
            if not origs:
                cambiar_estado(c, "error", "No encuentro el archivo original.")
                continue
            cambiar_estado(c, "procesando")
            datos = procesar.procesar(c, [o.name for o in origs], etiquetas_existentes())
            escribir_json(c / "resultado.json", datos)
            cambiar_estado(c, "listo")
        except procesar.ErrorProcesando as e:
            cambiar_estado(c, "error", str(e))
        except Exception as e:  # que un fallo no tumbe al trabajador
            cambiar_estado(c, "error", f"Error inesperado: {e}")
        finally:
            cola.task_done()


def trabajador_chat() -> None:
    while True:
        id_carta, qid = cola_chat.get()
        c = carpeta(id_carta) if id_carta else None
        ruta = chat_de(c) if c else CHAT_MEMORIA
        try:
            if id_carta and not (c and c.is_dir()):
                continue  # la carta se borro mientras esperaba
            chat = leer_chat(ruta)
            entrada = next((e for e in chat if e.get("id") == qid), None)
            if entrada is None:
                continue
            # Solo lo que se preguntó ANTES de esta pregunta cuenta como historial
            previo = chat[:chat.index(entrada)]
            if c:
                origs = archivos_originales(c)
                if not origs:
                    continue
                r = procesar.preguntar(c, [o.name for o in origs], previo, entrada["pregunta"])
                actualizar_pregunta(ruta, qid, respuesta=r, estado="listo", mensaje="")
            else:
                escribir_indice()
                r, ids = procesar.preguntar_memoria(CARTAS, previo, entrada["pregunta"], time.strftime("%Y-%m-%d"))
                citadas = [i for i in dict.fromkeys(ids) if (carpeta(i) and carpeta(i).is_dir())]
                actualizar_pregunta(ruta, qid, respuesta=r, cartas=citadas, estado="listo", mensaje="")
        except procesar.ErrorProcesando as e:
            actualizar_pregunta(ruta, qid, estado="error", mensaje=str(e))
        except Exception as e:
            actualizar_pregunta(ruta, qid, estado="error", mensaje=f"Error inesperado: {e}")
        finally:
            cola_chat.task_done()


def recuperar_pendientes() -> None:
    """Tras un reinicio, vuelve a encolar lo que se quedo a medias."""
    CARTAS.mkdir(exist_ok=True)
    for c in sorted(CARTAS.iterdir()):
        est = leer_json(c / "estado.json") if c.is_dir() else None
        if est and est.get("estado") in ("en_cola", "procesando"):
            cambiar_estado(c, "en_cola")
            cola.put(c.name)
        if c.is_dir():
            for e in leer_chat(chat_de(c)):
                if e.get("estado") == "pendiente":
                    cola_chat.put((c.name, e["id"]))
    for e in leer_chat(CHAT_MEMORIA):
        if e.get("estado") == "pendiente":
            cola_chat.put((None, e["id"]))


def nueva_carta(archivos: list) -> str:
    """archivos: [(nombre, bytes), ...] en el orden de la bandeja. Todos forman UNA misma carta."""
    id_ = time.strftime("%Y%m%d-%H%M%S") + "-" + secrets.token_hex(2)[:3]
    c = CARTAS / id_
    c.mkdir(parents=True)
    nombres = [Path(n).name for n, _ in archivos]
    for i, (nombre, datos) in enumerate(archivos, 1):
        ext = Path(nombre).suffix.lower()
        destino = f"original{ext}" if len(archivos) == 1 else f"original-{i:02d}{ext}"
        (c / destino).write_bytes(datos)
    escribir_json(c / "estado.json", {
        "estado": "en_cola", "mensaje": "",
        "nombre": nombres[0] if len(nombres) == 1 else f"{nombres[0]} (+{len(nombres) - 1})",
        "archivos": nombres,
        "creado": time.strftime("%Y-%m-%dT%H:%M:%S"),
    })
    cola.put(id_)
    return id_


# ---------- pagina ----------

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


def render_index() -> bytes:
    # Se lee en cada peticion: editar el HTML no exige reiniciar el servicio.
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    html = html.replace("{{UPTIME}}", fmt_uptime(time.time() - STARTED))
    html = html.replace("{{HOSTNAME}}", socket.gethostname())
    return html.encode()


# ---------- HTTP ----------

class Handler(BaseHTTPRequestHandler):
    server_version = "ElChismoso/0.5"

    def _send(self, code: int, body: bytes, ctype: str, extra=None) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code: int, datos) -> None:
        self._send(code, json.dumps(datos, ensure_ascii=False).encode(), "application/json; charset=utf-8",
                   {"Cache-Control": "no-store"})

    def _ruta(self):
        return self.path.split("?", 1)[0].rstrip("/") or "/"

    def do_GET(self):  # noqa: N802 (nombre impuesto por http.server)
        ruta = self._ruta()
        if ruta == "/":
            self._send(200, render_index(), "text/html; charset=utf-8")
        elif ruta == "/health":
            self._json(200, {"status": "ok", "uptime_s": int(time.time() - STARTED)})
        elif ruta == "/api/cartas":
            cs = [resumen_carta(c) for c in sorted(CARTAS.iterdir(), reverse=True) if c.is_dir()]
            self._json(200, cs)
        elif m := re.fullmatch(r"/api/cartas/([^/]+)", ruta):
            c = carpeta(m[1])
            if not c or not c.is_dir():
                return self._json(404, {"error": "No existe esa carta."})
            self._json(200, {**resumen_carta(c), "resultado": leer_json(c / "resultado.json")})
        elif m := re.fullmatch(r"/api/cartas/([^/]+)/chat", ruta):
            c = carpeta(m[1])
            if not c or not c.is_dir():
                return self._json(404, {"error": "No existe esa carta."})
            self._json(200, leer_chat(chat_de(c)))
        elif ruta == "/api/memoria/chat":
            self._json(200, leer_chat(CHAT_MEMORIA))
        elif m := re.fullmatch(r"/api/cartas/([^/]+)/original", ruta):
            c = carpeta(m[1])
            origs = archivos_originales(c) if c and c.is_dir() else []
            try:
                n = int(parse_qs(urlsplit(self.path).query).get("n", ["1"])[0])
            except ValueError:
                n = 1
            if not origs or not 1 <= n <= len(origs):
                return self._json(404, {"error": "No existe esa carta."})
            orig = origs[n - 1]
            ctype = mimetypes.guess_type(orig.name)[0] or "application/octet-stream"
            self._send(200, orig.read_bytes(), ctype, {"Content-Disposition": "inline"})
        else:
            self._send(404, "Aquí no hay nada que chismear.".encode(), "text/plain; charset=utf-8")

    def _leer_pregunta(self):
        """Lee {"pregunta": "..."} del cuerpo. Si algo falla ya responde el error y devuelve None."""
        try:
            n = int(self.headers.get("Content-Length", "0"))
            cuerpo = json.loads(self.rfile.read(min(n, 20000)).decode("utf-8"))
            pregunta = str(cuerpo.get("pregunta", "")).strip()
        except (ValueError, UnicodeDecodeError, AttributeError):
            self._json(400, {"error": "No entendí la pregunta."})
            return None
        if not pregunta:
            self._json(400, {"error": "Escribe una pregunta."})
            return None
        if len(pregunta) > MAX_PREGUNTA:
            self._json(413, {"error": f"La pregunta es muy larga (máximo {MAX_PREGUNTA} caracteres)."})
            return None
        return pregunta

    def do_POST(self):  # noqa: N802
        ruta = self._ruta()
        if ruta == "/api/cartas":
            try:
                n = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                n = 0
            # Bandeja: varios archivos en una sola petición. Cabecera X-Archivos = JSON
            # [{"n": nombre, "t": bytes}, ...] y cuerpo = los archivos pegados en ese orden.
            # Sin esa cabecera, un solo archivo (X-Filename), como siempre.
            if self.headers.get("X-Archivos"):
                try:
                    lista = json.loads(unquote(self.headers["X-Archivos"]))
                    tams = [int(a["t"]) for a in lista]
                    nombres = [str(a["n"]) for a in lista]
                except (ValueError, KeyError, TypeError):
                    return self._json(400, {"error": "No entendí la lista de archivos."})
            else:
                tams, nombres = [n], [unquote(self.headers.get("X-Filename", ""))]
            if not nombres or len(nombres) > MAX_ARCHIVOS:
                return self._json(400, {"error": f"Una carta lleva de 1 a {MAX_ARCHIVOS} archivos."})
            if any(Path(x).suffix.lower() not in EXTENSIONES for x in nombres):
                return self._json(400, {"error": "Solo PDF o imagen (png, jpg, webp, gif)."})
            if any(x <= 0 or x > MAX_BYTES for x in tams) or sum(tams) != n or n > MAX_TOTAL:
                return self._json(413, {"error": "Algún archivo está vacío o pasa de 25 MB (o todos juntos pasan de 100 MB)."})
            datos = [self.rfile.read(x) for x in tams]
            self._json(201, {"id": nueva_carta(list(zip(nombres, datos)))})
        elif m := re.fullmatch(r"/api/cartas/([^/]+)/chat", ruta):
            c = carpeta(m[1])
            if not c or not c.is_dir():
                return self._json(404, {"error": "No existe esa carta."})
            if (leer_json(c / "estado.json") or {}).get("estado") != "listo" or not (c / "resultado.json").exists():
                return self._json(409, {"error": "Espera a que termine de leer la carta antes de preguntarle."})
            pregunta = self._leer_pregunta()
            if pregunta:
                self._json(202, nueva_pregunta(chat_de(c), c.name, pregunta))
        elif ruta == "/api/memoria/chat":
            if not any((c / "resultado.json").exists() for c in CARTAS.iterdir() if c.is_dir()):
                return self._json(409, {"error": "Todavía no me he enterado de ninguna carta. Súbeme una primero."})
            pregunta = self._leer_pregunta()
            if pregunta:
                self._json(202, nueva_pregunta(CHAT_MEMORIA, None, pregunta))
        elif m := re.fullmatch(r"/api/cartas/([^/]+)/reintentar", ruta):
            c = carpeta(m[1])
            if not c or not c.is_dir():
                return self._json(404, {"error": "No existe esa carta."})
            cambiar_estado(c, "en_cola")
            cola.put(c.name)
            self._json(202, {"id": c.name})
        else:
            self._json(404, {"error": "Ruta desconocida."})

    def do_DELETE(self):  # noqa: N802
        mc = re.fullmatch(r"/api/cartas/([^/]+)/chat", self._ruta())
        if mc:
            c = carpeta(mc[1])
            if not c or not c.is_dir():
                return self._json(404, {"error": "No existe esa carta."})
            with candado_chat:
                chat_de(c).unlink(missing_ok=True)
            return self._json(200, {"vaciado": c.name})
        if self._ruta() == "/api/memoria/chat":
            with candado_chat:
                CHAT_MEMORIA.unlink(missing_ok=True)
            return self._json(200, {"vaciado": "memoria"})
        m = re.fullmatch(r"/api/cartas/([^/]+)", self._ruta())
        c = carpeta(m[1]) if m else None
        if not c or not c.is_dir():
            return self._json(404, {"error": "No existe esa carta."})
        shutil.rmtree(c)
        self._json(200, {"borrada": c.name})


def main() -> None:
    recuperar_pendientes()
    threading.Thread(target=trabajador, daemon=True).start()
    threading.Thread(target=trabajador_chat, daemon=True).start()
    httpd = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"El Chismoso escuchando en {HOST}:{PORT}", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
