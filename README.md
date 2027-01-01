<p align="center">
  <img src="assets/icon.svg" alt="El Chismoso" width="120">
</p>

<h1 align="center">El Chismoso</h1>

<p align="center">
  <em>Dame esa carta, que yo me entero de todo.</em><br>
  El asistente de casa que lee tus cartas en alemán y te las cuenta en cubano.
</p>

---

## Índice

- [Qué es](#qué-es)
- [Cómo funciona](#cómo-funciona)
- [Cómo luce](#cómo-luce)
- [Dónde funciona (y dónde está probado)](#dónde-funciona-y-dónde-está-probado)
  - [Importante: usa tu suscripción, no una API](#importante-usa-tu-suscripción-no-una-api)
- [Usarlo en tu casa (clonando el repo)](#usarlo-en-tu-casa-clonando-el-repo)
  - [Que no se apague con la tapa cerrada](#que-no-se-apague-con-la-tapa-cerrada)
- [Copia de seguridad en S3](#copia-de-seguridad-en-s3)
- [Probar sin instalar](#probar-sin-instalar)
- [Configuración](#configuración)
- [Estructura](#estructura)
  - [Si vienes de una versión anterior](#si-vienes-de-una-versión-anterior)
- [Privacidad](#privacidad)
- [Ojo](#ojo)
- [API rápida](#api-rápida)

## Qué es

Llega una carta en alemán. La fotografías o la escaneas, la subes a una página
de tu red local, y **El Chismoso** te devuelve, en español:

- la **traducción completa**,
- un **resumen** de dos o tres frases,
- los **puntos clave**,
- los **plazos** (con fecha) y los **montos** (a pagar o a recibir),
- **qué hacer**, paso a paso, y qué tan **urgente** es,
- y unas **etiquetas** para que todo quede organizado y se pueda filtrar.

Todo se queda en una biblioteca. La portada no la lista: es solo para **subir una carta** y
**preguntar** (arriba dice cuántas cartas ya leyó: "13 cartas que ya leí, así que pregunta").
Para verlas una por una, el botón **"Ver todas mis cartas"** abre una página aparte, con filtro
por etiqueta. Cada carta se abre en su propia página, y el botón Atrás del navegador te devuelve a la lista.

Si la carta tiene **varias páginas**, no hay problema: lo que eliges (una foto
por página, varios PDF, o una mezcla) cae primero en una **bandeja**, donde
puedes añadir más páginas, reordenarlas o quitar una que salió movida. Hasta que
no le das a **"Listo, chismosea"** no empieza a trabajar, y entonces trata todo
lo de la bandeja como **una sola carta**. Mientras la lee, ves una pantalla de espera
(el sobre con los ojos que miran a todos lados, "Chismoseando…") y, en cuanto
terminó, te lleva directo a la carta, sin buscarla en la lista. En la carta, una
insignia te dice si es un documento suelto (📄) o un grupo de archivos (📑).

Y si algo no queda claro, **dentro de cada carta puedes preguntarle más** a
Claude ("¿cuánto pagaría si me paso del plazo?", "¿quién firma?") y te responde
ahí mismo. Cada carta guarda su propio historial de preguntas y respuestas, y lo
ves cada vez que la abres.

Y como todas las cartas que ya leyó forman su **memoria**, también puedes
preguntarle por **todas a la vez** desde el cuadro de la portada: "¿tengo algún
plazo del Finanzamt este mes?", "¿cuánto tengo que pagar antes de que acabe el
año?", "¿ya puedo tirar las más viejas?". Puedes nombrar etiquetas (`#finanzamt`)
para acotar. Es un único cuadro de texto: Enter envía (Shift+Enter, línea nueva) o
el botón de la flecha, y la conversación aparece justo debajo, en la misma página,
con enlaces a las cartas que usó. "Listo, entendí" la cierra (queda guardada) y
"Ver mis preguntas anteriores" la vuelve a abrir.

En **"Ver todas mis cartas"** hay un **buscador de etiquetas**: escribes unas
letras, te sugiere las que coinciden (con cuántas cartas tiene cada una) y eliges
con el ratón o con las flechas y Enter. Debajo quedan, como botones rápidos, las 8
etiquetas más usadas, así que la lista de etiquetas puede crecer sin estorbar. Cada
tarjeta muestra solo el título, el remitente y sus etiquetas.

Dentro de cada carta, junto a sus etiquetas, el botón **"+ Agregar nuevo"** abre un
diálogo para ponerle **tus propias etiquetas**: escribes y, si no existe, te
ofrece crearla ("Crear #ivis"); si ya existe en otra carta, la eliges de la lista
y la reutilizas. Sirve para corregir al Chismoso cuando no entendió de quién o de
qué era una carta.

Para que siga rápido con cientos o miles de cartas, la portada solo pide cuántas hay,
y la lista se carga **de 10 en 10**: salen las 10 más recientes y un botón "Mostrar 10
más" trae las siguientes. Los filtros por etiqueta y las preguntas siempre cuentan con
**todas** las cartas, no solo con las que se ven.

## Cómo funciona

<p align="center">
  <img src="assets/flow.svg" alt="Flujo: navegador, servidor, Claude Code y resultado; las reglas alimentan a Claude" width="900">
</p>

- **Sin OCR y sin API de pago por uso.** La lectura la hace Claude Code en modo
  sin pantalla (`claude -p`) con tu suscripción de Claude. Lee PDF y fotos
  (pdf, png, jpg, jpeg, webp, gif; hasta 25 MB cada uno y 20 por carta).
- **Las reglas son archivos de texto**, sin tocar código:
  [`rules/letter.md`](rules/letter.md) manda al leer cada carta (cómo
  traducir, qué resaltar, qué etiquetas usar) y
  [`rules/questions.md`](rules/questions.md) manda en las preguntas sobre una
  carta y [`rules/memory.md`](rules/memory.md) en las preguntas sobre todas
  (por ejemplo, que filtre primero por etiquetas).
- **Reglas personales, solo tuyas.** Copia
  [`rules/personal.example.md`](rules/personal.example.md) a `rules/personal.md`
  y escribe ahí lo tuyo (por ejemplo: «las cartas son para Ana y Luis, etiquétalas
  con esos nombres»). Se añade después de las reglas base en cada lectura y cada
  pregunta, y si chocan mandan las tuyas. Está en `.gitignore`, así que no se
  sube a GitHub. Si el fichero no existe, no pasa nada.
- **Las preguntas parten de lo ya extraído.** Claude responde primero desde el
  análisis guardado de cada carta y solo vuelve a leer la original si la
  respuesta no está ahí. Claude solo lee: no puede borrar ni modificar tus cartas.
- **Solo habla de tus cartas.** Si le pides una poesía, un script o una receta,
  se disculpa con su gracia y te devuelve a lo suyo. Esa regla vive en
  `rules/memory.md` y `rules/questions.md`, y la puedes ajustar.
- **Claude solo puede leer**: la carpeta de la carta, o la de todas tus cartas
  cuando le preguntas por la biblioteca entera. No ejecuta comandos, no escribe
  archivos y no sale a internet. Y las reglas le dicen que lo que pone la carta
  son *datos*, nunca órdenes.
- **Sin base de datos**: cada carta es una carpeta en `letters/` con el original,
  su estado, su resultado y el historial de preguntas (`chat.json`). Si la carta
  llegó en varios archivos, se guardan todos (`original-01.jpg`, `original-02.pdf`…). Las
  preguntas sobre toda la memoria van en `letters/_memory.json`. Fácil de
  respaldar, fácil de entender.
- **Solo biblioteca estándar de Python**: nada que instalar con `pip`.
- Se anuncia en la red como **`chismoso.local`** (mDNS con Avahi), así que no
  hay que aprenderse ninguna IP.

## Cómo luce

<p align="center">
  <img src="assets/screenshots/home.png" alt="Portada de El Chismoso: zona para soltar cartas, cuadro para preguntar con la flecha de enviar y los botones de preguntas anteriores y de todas las cartas" width="460">
  &nbsp;
  <img src="assets/screenshots/tray.png" alt="La bandeja: tres fotos de una carta de varias páginas esperando el botón Listo, chismosea" width="460">
</p>

<p align="center">
  <img src="assets/screenshots/detail.png" alt="Detalle de una carta: en corto, lo importante, plazos, dinero y qué hacer" width="460">
  &nbsp;
  <img src="assets/screenshots/chat.png" alt="Dentro de una carta, el cuadro para preguntarle más al Chismoso, con su historial" width="460">
</p>

<p align="center">
  <img src="assets/screenshots/memory.png" alt="Portada con una pregunta sobre todas las cartas y su respuesta justo debajo del cuadro de texto" width="460">
  &nbsp;
  <img src="assets/screenshots/letters.png" alt="Página de todas las cartas: buscador de etiquetas y tarjetas con título, remitente y etiquetas" width="460">
</p>

<p align="center"><sub>
  De izquierda a derecha y de arriba abajo: la portada, la bandeja para armar una carta
  de varias páginas, el detalle de una carta, las preguntas dentro de una carta, las
  preguntas sobre todas las cartas a la vez (la respuesta sale debajo del cuadro) y la
  página con todas las cartas y su buscador de etiquetas.<br>
  Capturas con cartas ficticias de ejemplo (recordatorios y avisos inventados).
  La página se adapta al móvil y cambia sola entre modo claro y oscuro.
</sub></p>

## Dónde funciona (y dónde está probado)

El Chismoso corre hoy, de forma permanente, en **un solo setup**. Solo ahí está
probado; en otros puede funcionar o no.

| Pieza | Setup probado |
|---|---|
| Sistema | **Ubuntu 26.04.1 LTS** (GNOME/Wayland), kernel 7.0, en un portátil |
| Cómo corre | **Servicio de systemd** (arranca con la PC, se reinicia solo si se cae) |
| Python | **3.14**, solo biblioteca estándar (sin `pip`) |
| Claude | **Claude Code 2.1.x**, con **sesión iniciada por suscripción** (`claude auth login`, plan Max), exactamente igual que cuando lo usas a mano desde una terminal |
| Red | Wifi doméstica; nombre `chismoso.local` anunciado con **Avahi** (mDNS) |
| Paquetes del sistema | `avahi-daemon`, `python3-dbus`, `python3-gi`, `poppler-utils` |

No he probado: otras distribuciones, macOS ni Windows, ni clientes que no
resuelvan `.local` (algunos Android antiguos y redes con aislamiento de
clientes no lo hacen; ahí hay que usar la IP). Tampoco hay pruebas
automáticas: lo verificado es el flujo real subiendo cartas desde el
navegador. Lo mejor probado son los PDF con texto y las fotos; los **PDF
escaneados** (solo imagen) usan un camino con `poppler-utils` que todavía no he
validado con documentos reales.

### Importante: usa tu suscripción, no una API

El Chismoso no tiene ni pide clave de API. Llama al programa `claude` con la
sesión que ya tengas iniciada en esa cuenta de usuario, así que **lo que
consume es tu suscripción de Claude**, no saldo de API. Por eso:

- **Cada persona necesita su propia cuenta de Claude con suscripción** y haber
  hecho `claude auth login` con el **mismo usuario de Linux** con el que corre
  el servicio. Las credenciales viven en `~/.claude` de ese usuario.
- Si existe la variable `ANTHROPIC_API_KEY`, El Chismoso la **ignora a
  propósito** para no facturarte por uso sin querer.
- La sesión caduca de vez en cuando; si las cartas empiezan a fallar, vuelve a
  correr `claude auth login`.
- Tu uso cuenta contra los límites de tu plan, como cualquier otra sesión de
  Claude Code.

## Usarlo en tu casa (clonando el repo)

Pasos, en una máquina Ubuntu que vaya a estar siempre encendida:

**1. Dependencias del sistema**

```bash
sudo apt install -y git python3 python3-dbus python3-gi avahi-daemon poppler-utils
```

**2. Claude Code, con tu suscripción** (con el usuario que correrá el servicio,
no con root)

Instálalo siguiendo la [guía oficial](https://code.claude.com/docs) y entra:

```bash
claude auth login      # abre el navegador; elige tu cuenta con suscripción
claude auth status     # compruébalo
```

Debe quedar en `~/.local/bin/claude`. Si lo tienes en otra ruta, pásala en
`CHISMOSO_CLAUDE` (ver más abajo).

**3. Clonar e instalar el servicio**

```bash
git clone https://github.com/rejamen/el_chismoso.git
cd el_chismoso
sudo ./deploy/install.sh
```

El instalador usa **tu usuario** (el que llamó a `sudo`) y **la carpeta donde
clonaste**: crea `chismoso.service` y `chismoso-mdns.service` en
`/etc/systemd/system/`, los activa al arrancar y los reinicia. No mueve ni
copia el código; si cambias la carpeta de sitio, vuelve a correr
`install.sh` desde la nueva ruta.

**4. Abrir**

Desde cualquier dispositivo de la misma red: <http://chismoso.local>
(o `http://IP-de-la-PC` si tu dispositivo no resuelve `.local`).

**5. Probar con una carta**

Sube un PDF o una foto. Tarda entre unos segundos y un par de minutos según el
tamaño. El resultado aparece solo en la biblioteca.

Para quitarlo: `sudo ./deploy/install.sh --uninstall`.

Notas:
- Si cambias `app/server.py` o `app/processing.py`, reinicia con
  `sudo systemctl restart chismoso`. La página (`app/static/index.html`) y las
  reglas (`rules/*.md`) se leen en cada uso, sin reiniciar.
- Los registros: `journalctl -u chismoso -f`.
- Dentro de las reglas y de la página todo está en español; si tus cartas no
  son en alemán, cambia `rules/letter.md` (y las reglas de las preguntas).

### Que no se apague con la tapa cerrada

Si lo corres en un portátil:

```bash
sudo ./deploy/always-on.sh             # tapa cerrada = sigue encendido
sudo ./deploy/always-on.sh --revert  # deshacerlo
```

Ignora el cierre de tapa y la suspensión por inactividad, y apaga el ahorro de
energía del wifi. Deja el cargador enchufado: el único apagón aceptable es que
se acabe la batería.

## Copia de seguridad en S3

Tus cartas, los análisis y los chats viven solo en `letters/`, y `rules/personal.md`
no está en git. Si el disco se muere, se pierden. Para evitarlo hay una copia
diaria a un bucket de S3 (opcional):

- `tools/backup.sh` espeja `letters/` y `rules/personal.md` al bucket. Si borras una
  carta, desaparece también de la copia.
- **El versionado del bucket es la red de seguridad**: lo borrado o sobrescrito se
  guarda hasta que una regla del bucket lo elimina (recomendado: 30 días).
- Dos frenos: no copia una carpeta vacía o inexistente, y se detiene si la copia
  borraría más de la mitad de lo guardado. `--force` se salta ambos.
- **Te avisa en la página.** Cada ejecución deja su resultado en `backup-status.json`
  (fuera de git). En la portada, al pie sale «Última copia de seguridad: hoy 03:00 ✓ · 1,2 GB
  guardados» (solo cuenta lo actual; las versiones viejas que guarda el bucket no).
  Si la última falló, o si hace más de 36 horas que no hay una buena (por ejemplo,
  porque el temporizador no corrió), sale un aviso rojo arriba con el motivo.
- Un temporizador de systemd lo lanza **cada día a las 03:00** (y al arrancar, si
  el equipo estaba apagado). Los resultados se ven con `journalctl -u chismoso-backup`.

**Preparar el bucket** (en la consola de AWS, una vez):
1. Crea un bucket privado (con todo el acceso público bloqueado), con **versionado** y cifrado por defecto.
2. En *Management*, una regla de ciclo de vida que borre las versiones no actuales a los 30 días (y los marcadores de borrado vencidos).
3. Crea un usuario IAM solo para esto, con una política que permita únicamente
   `s3:ListBucket` sobre el bucket y `s3:GetObject`, `s3:PutObject`, `s3:DeleteObject`
   sobre `bucket/*`. Crea su clave de acceso.

**Activarlo** (en la máquina del Chismoso):

```bash
aws configure --profile chismoso      # pega ahí la clave; nunca en el repo
cp backup.env.example backup.env      # pon el nombre del bucket y la región
tools/backup.sh                       # primera copia a mano
sudo ./deploy/install.sh              # instala el temporizador si existe backup.env
```

`backup.env` está en `.gitignore`. **Restaurar** (por ejemplo en una máquina nueva,
con el repo clonado, `aws` configurado y `backup.env` puesto):

```bash
sudo systemctl stop chismoso          # si ya está corriendo
tools/restore.sh                      # baja letters/ y rules/personal.md
sudo systemctl start chismoso
```

`tools/restore.sh` no escribe sobre una carpeta `letters/` que ya tenga contenido.
Para probar una restauración sin tocar nada: `tools/restore.sh --root /tmp/prueba`.

## Probar sin instalar

```bash
CHISMOSO_PORT=8080 CHISMOSO_LETTERS=/tmp/letters python3 app/server.py
```

## Configuración

Variables de entorno (opcionales):

| Variable | Para qué sirve | Por defecto |
|---|---|---|
| `CHISMOSO_PORT` | Puerto HTTP | `8080` (el servicio usa `80`) |
| `CHISMOSO_LETTERS` | Dónde se guardan las cartas | `./letters` |
| `CHISMOSO_CLAUDE` | Ruta del ejecutable de Claude Code | `~/.local/bin/claude` |
| `CHISMOSO_MODEL` | Modelo a usar | el de tu Claude Code |
| `CHISMOSO_TIMEOUT` | Segundos máximos por carta o pregunta | `600` |
| `CHISMOSO_MDNS_NAME` | Nombre en la red local | `chismoso.local` |

## Estructura

```
app/        servidor HTTP, cola, llamada a Claude, migración de datos y alias mDNS
  static/   la página (una sola, sin dependencias)
rules/      las reglas que sigue Claude: al leer cartas y al responder preguntas (editables)
deploy/     servicios systemd y scripts de instalación
tools/      cartas inventadas para pruebas (solo json) y la copia/restauración en S3
assets/     el icono, el diagrama y las capturas del README
letters/    tus cartas (se crea sola; fuera del repo)
```

### Si vienes de una versión anterior

Hasta la v0.5 todo el código y los datos usaban nombres en español (`cartas/`,
`estado.json`, `resultado.json`…). Desde la v0.6 el código y los datos van en
inglés (`letters/`, `status.json`, `result.json`…); la interfaz sigue en
español. Al arrancar, el servidor **migra solo** una carpeta `cartas/` antigua:
antes hace una copia de seguridad completa (`cartas.bak-<fecha>/`, fuera del
repo) y luego convierte cada carta. Si todo funciona bien, puedes borrar la copia.

## Privacidad

Las cartas tienen datos personales, así que **nunca entran al repositorio**:
el `.gitignore` excluye `letters/`, `examples/` y cualquier PDF o imagen.
Las cartas se envían a Claude (Anthropic) para leerlas; aparte de eso, todo se
queda en tu máquina.

## Ojo

- **No tiene login.** Cualquiera que esté en tu red local puede ver y borrar
  las cartas. Úsalo en una red de confianza.
- La sesión de Claude caduca de vez en cuando; si las cartas empiezan a dar
  error, vuelve a correr `claude auth login`.
- Preguntar por toda la biblioteca lee cada vez las fichas de todas las cartas;
  con muchas cartas tardará más. Eso **no lo he probado** con una biblioteca grande.
  Lo que sí medí es la lista de cartas: con 3000 cartas inventadas (`tools/make_dummy_letters.py`)
  la lista pasó de 1,4 MB y 0,4 s a unos 2 KB y 0,15 s. Con decenas de miles de
  cartas habría que guardar un índice.
- Esto es la versión 0: la persistencia son archivos en disco; la copia de
  seguridad diaria a S3 es opcional (ver más arriba).

## API rápida

| Método | Ruta | Qué hace |
|---|---|---|
| `GET` | `/api/letters` | Una página de la biblioteca, la más reciente primero. Parámetros: `limit` (por defecto 20, máximo 100), `offset` y `tag` (filtra sobre todas las cartas). Responde `{"items": [...], "total": coinciden con el filtro, "all": todas, "tags": [las 8 más usadas, como {"tag", "count"}], "pending": cartas en proceso}` |
| `POST` | `/api/letters/<id>/tags` | Agrega una etiqueta tuya a la carta (cuerpo JSON `{"tag": "..."}`; se normaliza a minúsculas, sin acentos y con guiones; máximo 20 por carta) |
| `GET` | `/api/tags` | Busca etiquetas. Parámetros: `q` (texto a buscar; vacío = las más usadas) y `limit` (por defecto 12, máximo 50). Responde `[{"tag": ..., "count": ...}]` |
| `POST` | `/api/letters` | Sube una carta. Un archivo: cuerpo = archivo y cabecera `X-Filename`. Varios (la bandeja): cabecera `X-Files` (JSON `[{"name": nombre, "size": bytes}]`, URL-encoded) y cuerpo = los archivos pegados en ese orden |
| `GET` | `/api/letters/<id>` | Detalle y resultado |
| `GET` | `/api/letters/<id>/original` | El archivo original (`?n=2` para el segundo, si la carta llegó en varios) |
| `GET` / `POST` / `DELETE` | `/api/letters/<id>/chat` | Historial de preguntas de una carta / hacer una pregunta (cuerpo JSON `{"question": "..."}`, se responde en segundo plano) / vaciar el historial |
| `GET` / `POST` / `DELETE` | `/api/memory/chat` | Lo mismo, pero preguntando por todas las cartas a la vez |
| `POST` | `/api/letters/<id>/retry` | Vuelve a procesarla |
| `DELETE` | `/api/letters/<id>` | La borra |
| `GET` | `/api/backup` | Estado de la copia en S3: `{"state": "off"\|"pending"\|"ok"\|"stale"\|"failed", "last_ok", "hours", "reason", "bytes"}` |
| `GET` | `/health` | Comprobación de vida |
