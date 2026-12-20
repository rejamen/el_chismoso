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
from urllib.parse import unquote

sys.path.insert(0, str(Path(__file__).resolve().parent))
import procesar  # noqa: E402

HOST = os.environ.get("CHISMOSO_HOST", "0.0.0.0")
PORT = int(os.environ.get("CHISMOSO_PORT", "8080"))
STARTED = time.time()
STATIC = Path(__file__).resolve().parent / "static"
CARTAS = Path(os.environ.get("CHISMOSO_CARTAS", procesar.RAIZ / "cartas"))
MAX_BYTES = 25 * 1024 * 1024
EXTENSIONES = {".pdf", ".png", ".jpg", ".jpeg", ".webp", ".gif"}
ID_RE = re.compile(r"^\d{8}-\d{6}-[0-9a-f]{3}$")

cola: "queue.Queue[str]" = queue.Queue()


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


def archivo_original(c: Path):
    return next(iter(sorted(c.glob("original.*"))), None)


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
        "creado": est.get("creado", ""),
        "titulo": res.get("titulo", ""),
        "remitente": res.get("remitente", ""),
        "tipo": res.get("tipo", ""),
        "fecha_carta": res.get("fecha_carta", ""),
        "urgencia": res.get("urgencia", ""),
        "resumen": res.get("resumen", ""),
        "etiquetas": res.get("etiquetas", []),
    }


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
            orig = archivo_original(c)
            if orig is None:
                cambiar_estado(c, "error", "No encuentro el archivo original.")
                continue
            cambiar_estado(c, "procesando")
            datos = procesar.procesar(c, orig.name, est.get("instruccion", ""), etiquetas_existentes())
            escribir_json(c / "resultado.json", datos)
            cambiar_estado(c, "listo")
        except procesar.ErrorProcesando as e:
            cambiar_estado(c, "error", str(e))
        except Exception as e:  # que un fallo no tumbe al trabajador
            cambiar_estado(c, "error", f"Error inesperado: {e}")
        finally:
            cola.task_done()


def recuperar_pendientes() -> None:
    """Tras un reinicio, vuelve a encolar lo que se quedo a medias."""
    CARTAS.mkdir(exist_ok=True)
    for c in sorted(CARTAS.iterdir()):
        est = leer_json(c / "estado.json") if c.is_dir() else None
        if est and est.get("estado") in ("en_cola", "procesando"):
            cambiar_estado(c, "en_cola")
            cola.put(c.name)


def nueva_carta(nombre: str, datos: bytes, instruccion: str) -> str:
    ext = Path(nombre).suffix.lower()
    id_ = time.strftime("%Y%m%d-%H%M%S") + "-" + secrets.token_hex(2)[:3]
    c = CARTAS / id_
    c.mkdir(parents=True)
    (c / f"original{ext}").write_bytes(datos)
    escribir_json(c / "estado.json", {
        "estado": "en_cola", "mensaje": "", "nombre": Path(nombre).name,
        "instruccion": instruccion, "creado": time.strftime("%Y-%m-%dT%H:%M:%S"),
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
    server_version = "ElChismoso/0.3"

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
        elif m := re.fullmatch(r"/api/cartas/([^/]+)/original", ruta):
            c = carpeta(m[1])
            orig = archivo_original(c) if c and c.is_dir() else None
            if not orig:
                return self._json(404, {"error": "No existe esa carta."})
            ctype = mimetypes.guess_type(orig.name)[0] or "application/octet-stream"
            self._send(200, orig.read_bytes(), ctype, {"Content-Disposition": "inline"})
        else:
            self._send(404, "Aquí no hay nada que chismear.".encode(), "text/plain; charset=utf-8")

    def do_POST(self):  # noqa: N802
        ruta = self._ruta()
        if ruta == "/api/cartas":
            nombre = unquote(self.headers.get("X-Filename", ""))
            instruccion = unquote(self.headers.get("X-Instruccion", "")).strip()[:1000]
            ext = Path(nombre).suffix.lower()
            try:
                n = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                n = 0
            if ext not in EXTENSIONES:
                return self._json(400, {"error": "Solo PDF o imagen (png, jpg, webp, gif)."})
            if n <= 0 or n > MAX_BYTES:
                return self._json(413, {"error": "El archivo está vacío o pasa de 25 MB."})
            datos = self.rfile.read(n)
            self._json(201, {"id": nueva_carta(nombre, datos, instruccion)})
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
        m = re.fullmatch(r"/api/cartas/([^/]+)", self._ruta())
        c = carpeta(m[1]) if m else None
        if not c or not c.is_dir():
            return self._json(404, {"error": "No existe esa carta."})
        shutil.rmtree(c)
        self._json(200, {"borrada": c.name})


def main() -> None:
    recuperar_pendientes()
    threading.Thread(target=trabajador, daemon=True).start()
    httpd = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"El Chismoso escuchando en {HOST}:{PORT}", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
