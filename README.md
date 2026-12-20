<p align="center">
  <img src="assets/icono.svg" alt="El Chismoso" width="120">
</p>

<h1 align="center">El Chismoso</h1>

<p align="center">
  <em>Dame esa carta, que yo me entero de todo.</em><br>
  El asistente de casa que lee tus cartas en alemán y te las cuenta en cristiano.
</p>

---

## Qué es

Llega una carta en alemán. La fotografías o la escaneas, la subes a una página
de tu red local, y **El Chismoso** te devuelve, en español:

- la **traducción completa**,
- un **resumen** de dos o tres frases,
- los **puntos clave**,
- los **plazos** (con fecha) y los **montos** (a pagar o a recibir),
- **qué hacer**, paso a paso, y qué tan **urgente** es,
- y unas **etiquetas** para que todo quede organizado y se pueda buscar.

Todo se queda en una biblioteca ("Lo que ya sé") con búsqueda y filtro por etiqueta.

## Cómo funciona

```
 navegador ──subir carta──▶ servidor (Python) ──▶ claude -p (Claude Code) ──▶ resultado.json
 chismoso.local              cola de 1 trabajo       lee la carta con las          traducción, plazos,
                                                     reglas de reglas/general.md   montos, etiquetas…
```

- **Sin OCR y sin API de pago por uso.** La lectura la hace Claude Code en modo
  sin pantalla (`claude -p`) con tu suscripción de Claude. Lee PDF y fotos
  (pdf, png, jpg, jpeg, webp, gif; hasta 25 MB).
- **Las reglas son un archivo de texto**: [`reglas/general.md`](reglas/general.md).
  Si quieres que traduzca distinto, que resalte otras cosas o que use otras
  etiquetas, lo editas ahí, sin tocar código.
- **Claude solo puede leer** la carpeta de la carta: no ejecuta comandos, no
  escribe archivos y no sale a internet. Y las reglas le dicen que lo que
  pone la carta son *datos*, nunca órdenes.
- **Sin base de datos**: cada carta es una carpeta en `cartas/` con el original,
  su estado y su resultado. Fácil de respaldar, fácil de entender.
- **Solo biblioteca estándar de Python**: nada que instalar con `pip`.
- Se anuncia en la red como **`chismoso.local`** (mDNS con Avahi), así que no
  hay que aprenderse ninguna IP.

## Requisitos

- Linux con systemd y Avahi (probado en Ubuntu).
- Python 3 y `python3-dbus` (para el alias `.local`).
- [Claude Code](https://claude.com/claude-code) instalado y con sesión
  iniciada (`claude auth login`) en una cuenta con suscripción.
- Opcional: `poppler-utils` (`pdftotext`, `pdftoppm`) para PDFs escaneados.

## Instalar

```bash
git clone git@github.com:rejamen/el_chismoso.git
cd el_chismoso
sudo ./deploy/install.sh
```

Eso instala dos servicios de systemd (`chismoso` y `chismoso-mdns`), los
activa al arrancar y los reinicia con el código actual. Abre
<http://chismoso.local> desde cualquier dispositivo de la casa.

Para quitarlo: `sudo ./deploy/install.sh --uninstall`.

### Que no se apague con la tapa cerrada

Si lo corres en un portátil:

```bash
sudo ./deploy/siempre-activo.sh             # tapa cerrada = sigue encendido
sudo ./deploy/siempre-activo.sh --revertir  # deshacerlo
```

Ignora el cierre de tapa y la suspensión por inactividad, y apaga el ahorro de
energía del wifi. Deja el cargador enchufado: el único apagón aceptable es que
se acabe la batería.

## Probar sin instalar

```bash
CHISMOSO_PORT=8080 CHISMOSO_CARTAS=/tmp/cartas python3 app/server.py
```

## Configuración

Variables de entorno (opcionales):

| Variable | Para qué sirve | Por defecto |
|---|---|---|
| `CHISMOSO_PORT` | Puerto HTTP | `8080` (el servicio usa `80`) |
| `CHISMOSO_CARTAS` | Dónde se guardan las cartas | `./cartas` |
| `CHISMOSO_CLAUDE` | Ruta del ejecutable de Claude Code | `~/.local/bin/claude` |
| `CHISMOSO_MODELO` | Modelo a usar | el de tu Claude Code |
| `CHISMOSO_TIMEOUT` | Segundos máximos por carta | `600` |
| `CHISMOSO_MDNS_NAME` | Nombre en la red local | `chismoso.local` |

## Estructura

```
app/        servidor HTTP, cola, llamada a Claude y alias mDNS
  static/   la página (una sola, sin dependencias)
reglas/     las reglas que sigue Claude (editables)
deploy/     servicios systemd y scripts de instalación
assets/     el icono
cartas/     tus cartas (se crea sola; fuera del repo)
```

## Privacidad

Las cartas tienen datos personales, así que **nunca entran al repositorio**:
el `.gitignore` excluye `cartas/`, `ejemplos/` y cualquier PDF o imagen.
Las cartas se envían a Claude (Anthropic) para leerlas; aparte de eso, todo se
queda en tu máquina.

## Ojo

- **No tiene login.** Cualquiera que esté en tu red local puede ver y borrar
  las cartas. Úsalo en una red de confianza.
- La sesión de Claude caduca de vez en cuando; si las cartas empiezan a dar
  error, vuelve a correr `claude auth login`.
- Esto es la versión 0: la persistencia son archivos en disco, sin respaldos
  automáticos.

## API rápida

| Método | Ruta | Qué hace |
|---|---|---|
| `GET` | `/api/cartas` | Lista las cartas |
| `POST` | `/api/cartas` | Sube una (cuerpo = archivo; cabeceras `X-Filename`, `X-Instruccion`) |
| `GET` | `/api/cartas/<id>` | Detalle y resultado |
| `GET` | `/api/cartas/<id>/original` | El archivo original |
| `POST` | `/api/cartas/<id>/reintentar` | Vuelve a procesarla |
| `DELETE` | `/api/cartas/<id>` | La borra |
| `GET` | `/health` | Comprobación de vida |
