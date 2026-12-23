# MiTube — Portal Multimedia (estilo YouTube Music)

![Pruebas](https://github.com/BarraMan/MiTube/actions/workflows/tests.yml/badge.svg)

**Español** · [English](README.en.md)

Portal responsivo de reproducción de música y video con **switch Audio/Video en tiempo real**, modo cinema, cola con autoplay, animaciones que siguen el ritmo, listas privadas y compartidas, app instalable, buscador global, descargas y panel de administración. Backend FastAPI + SQLite; frontend HTML/CSS/JS vanilla en modo oscuro.

## Capturas

| Reproduciendo video | Modo audio (misma pista, sin cortes) |
|---|---|
| ![Reproductor en modo video](docs/player-video.png) | ![Reproductor en modo audio con portada](docs/player-audio.png) |

| Panel de administración | Móvil |
|---|---|
| ![Panel de administración](docs/admin.png) | ![Vista móvil](docs/mobile.png) |

## Requisitos

- Python 3.11+
- FFmpeg y ffprobe en el PATH (`sudo apt install ffmpeg`)

## Instalación y arranque

```bash
cd media-portal
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# 1. Crear el administrador inicial (la BD se inicializa sola)
ADMIN_INITIAL_PASSWORD='TuClaveSegura#2026' python seed.py
# Si omites la variable, se genera una clave aleatoria y se muestra UNA sola vez.

# 2. (Opcional) Generar contenido de demostración
python make_samples.py

# 3. Arrancar el servidor
python -m uvicorn server.main:app --host 0.0.0.0 --port 9000 --no-proxy-headers
```

Abre `http://localhost:9000` en el navegador.

| Variable | Para qué sirve | Valor por defecto |
|---|---|---|
| `MITUBE_DB` | Archivo de la base de datos | `portal.db` del proyecto |
| `MITUBE_MEDIA` | Carpeta de medios | `media/` del proyecto |
| `MITUBE_RITMO_MAX_MB` | Tope de la caché del análisis de ritmo, junto a la base de datos | `256` |
| `MITUBE_FONDO_MAX_MB` | Tope de la caché del audio para la pantalla apagada, junto a la base de datos | `512` |
| `MITUBE_COPIAS` | Carpeta de las copias para el televisor; fuera de la de medios | `copias/` del proyecto |
| `MITUBE_COPIAS_MAX_MB` | Tope de esas copias; al llenarse salen las que llevan más tiempo sin usarse | `10240` |
| `MITUBE_COPIAS_PRECALENTAR` | Con `1`, prepara toda la biblioteca por adelantado | `0` |
| `MITUBE_PROXIES_CONFIABLES` | IP o CIDR (separados por comas) del proxy o túnel que entrega el tráfico | vacío: ninguno |
| `TMPDIR` | Temporales de las subidas; necesita espacio para el doble del archivo más grande | `/tmp` |

## Reproductor y animaciones

Un clic o un toque en el video o la carátula pausa y reanuda; también la barra espaciadora.

En pantalla completa los controles quedan encima del video o la carátula. Se ocultan tras 3 segundos sin actividad y reaparecen al mover el ratón, tocar o usar el teclado; en pausa se quedan. En el celular, el primer toque solo los muestra. Teclas: espacio (pausa), ← y → (5 segundos), ↑ y ↓ (volumen), F (entrar y salir) y Esc (salir). El iPhone no ofrece esa función para elementos comunes: ahí el reproductor cubre la ventana y la barra de Safari puede seguir a la vista; en la app instalada no aparece.

Cuando no hay video, la carátula queda al frente y detrás se mueve una animación con sus colores: **Espectrógrafo**, **Doppler**, **Fractal**, **Nebulosa** o **Siluetas bailando**. El selector «Animación» permite fijar una, quitarlas con «Ninguna» o dejar el **Carrusel** (predeterminado), que cambia con cada tema y cada 45 segundos. El navegador recuerda la elección. Se detienen en pausa y con la pestaña oculta, y casi no se mueven si el sistema pide reducir el movimiento.

El ritmo sale del audio real: el servidor calcula con FFmpeg, una sola vez por tema y con prioridad baja, la intensidad de 7 bandas 25 veces por segundo (`GET /api/tracks/{id}/ritmo`) y la guarda en `ritmo/`, junto a la base de datos. Esa carpeta se puede borrar: se vuelve a generar. Mientras el análisis no está listo, la animación se mueve con suavidad.

Para agregar otra animación, crea su módulo en `static/js/visuales/` y regístralo en `index.js`.

## Modos de reproducción y tema inicial

A los lados de los botones de reproducción, también en pantalla completa:

- **Aleatorio:** baraja lo que falta de la cola y no repite ninguno hasta agotarla. Al apagarlo se sigue el orden original desde el tema actual.
- **Repetir:** no, toda la cola o solo este tema. Con toda la cola y aleatorio, cada vuelta se baraja de nuevo y no empieza por el tema con que terminó la anterior. Al repetir un tema, «siguiente» sí avanza.

La cola es la lista abierta o toda la biblioteca con el filtro, la búsqueda y el orden elegidos, no solo la página a la vista. «Anterior» regresa por lo que de verdad se escuchó. El navegador recuerda los dos modos, y funcionan igual con la pantalla apagada y en el televisor.

Al abrir MiTube queda listo, en pausa, un tema al azar de toda la biblioteca. No cuenta como reproducción ni aparece en la pantalla bloqueada hasta que se pulsa reproducir. Se omiten los temas sin archivo y los que dicen «audiolibro» o «audiobook» en el género, el título, el artista o el álbum.

Las repeticiones cuentan como cualquier reproducción: una por usuario y tema cada 5 minutos.

## Con la pantalla apagada o en otra app

Los navegadores móviles pausan el `<video>` al ocultarse la página, pero no el `<audio>`. Por eso, al ocultarse, el sonido pasa a un `<audio>` en el mismo segundo, sigue de un tema a otro y regresa al video al volver. Lo que pausa el usuario, una llamada u otra app no se reanuda solo.

- **Qué suena:** si el audio del tema se extrajo del video, ese archivo. Si es una grabación aparte, puede durar distinto o ir desfasada; entonces se usa la pista del propio video, que el servidor separa con FFmpeg la primera vez (`GET /api/stream/{id}/fondo`; responde 202 mientras la prepara) y guarda en `fondo/`, junto a la base de datos. Esa carpeta se puede borrar. No se usa el archivo de video en el `<audio>` porque Chrome para Android también lo pausa. Los temas que empiezan con la pantalla apagada usan el audio del tema.
- **Android:** con la página oculta, el tema siguiente se prepara en un segundo `<audio>` antes de que termine el actual, para no perder los controles de la pantalla bloqueada entre uno y otro.
- **iPhone:** el sistema puede cerrar el audio de la app instalada cuando un tema termina; se cambia al siguiente una fracción de segundo antes del final.
- **Video sin imagen:** si el dispositivo no puede mostrar un video (por ejemplo, AV1 en un iPhone sin decodificador), se escucha solo el audio y se avisa.

## Transmitir al televisor

El botón de transmitir aparece junto a los controles solo si el navegador encuentra dónde: **Google Cast** en Chrome (Android y computadora) y **AirPlay** en Safari (iPhone, iPad y Mac). Lo que suena sigue en el dispositivo hasta que el televisor lo tiene listo. Desde MiTube se controlan pausa, posición, volumen y cambio de tema; al dejar de transmitir, el tema queda en pausa en el mismo segundo. Con Google Cast el televisor guarda los siguientes temas que ya estén listos (hasta 20 en total) y sigue aunque el teléfono se bloquee. Los cambios de modo o de lista también llegan a su cola; si el televisor no la informa completa, el tema se vuelve a cargar en el mismo segundo y se oye un corte breve. Con el teléfono suspendido, «repetir toda la cola» da vueltas sobre los temas que ya tiene.

- **Requisitos:** HTTPS con un certificado válido y que el televisor pueda abrir la dirección de MiTube por su cuenta. Si delante hay otra capa de acceso (un inicio de sesión del proxy o del túnel), debe dejar pasar `/api/tv/`.
- **Televisores:** los que traen Google Cast (Google TV, Android TV y algunos LG y Samsung recientes) o AirPlay (muchos LG, Samsung, Sony y Roku desde 2018 o 2019). Depende del modelo. Roku no tiene Google Cast. A un televisor sin ninguno de los dos se le puede conectar un Chromecast, un Google TV o un Apple TV.
- **Enlaces firmados:** el televisor no tiene la sesión, así que recibe un enlace que abre un solo archivo de un solo tema, solo para leerlo. Vence a las 6 horas más la duración del tema y deja de valer al cerrar la sesión o desactivar al usuario. MiTube no lo escribe en su registro, pero un proxy o túnel puede anotarlo en el suyo.
- **Copias compatibles:** si el original no es H.264 (hasta High 4.1) con AAC, se prepara una copia MP4 de hasta 720p y se muestra «Preparando para el televisor» con el avance. Se hace una a la vez, con prioridad baja, y se cancela si ya nadie la espera. Los originales no se modifican. Si no hay espacio o el video está dañado, se transmite el audio.
- **Dónde quedan:** en `MITUBE_COPIAS`. La base de datos guarda rutas relativas: para mover la carpeta basta copiarla y cambiar la variable. También se puede borrar. En Docker es el volumen `copias`; sin él y con el contenedor de solo lectura, se transmiten los originales compatibles y el audio.
- **Preparar toda la biblioteca** (`MITUBE_COPIAS_PRECALENTAR=1`) empieza por lo más escuchado y se detiene al llegar al tope. Puede ocupar el procesador durante días.
- **Google:** el botón descarga el SDK de Google Cast al tocarlo por primera vez, no antes. AirPlay no usa código de terceros.

## Instalar como aplicación

Con HTTPS (o en `localhost`), el portal sugiere instalarse con un aviso que no interrumpe la entrada ni la reproducción. En iPhone y iPad muestra los pasos: Compartir → Agregar a inicio. Con «Ahora no» vuelve a sugerirlo a los 14 días; instalado, no aparece. La pantalla bloqueada muestra la carátula y los controles.

Sin conexión se abre la interfaz con un aviso, pero no hay música: en el dispositivo solo se guardan los archivos de la interfaz, nunca la API, los medios ni datos de la sesión.

## Listas de reproducción

Cada usuario crea sus propias listas y nadie más puede verlas, ni siquiera un administrador desde el portal.

- **Agregar:** menú de tres puntos de cada tema → "Agregar a una lista…", o el botón junto a "Descargar tema actual".
- **Guardar la cola:** botón "Guardar la cola actual" en la pestaña **Listas**. Si tiene más de 1,000 temas, se guardan el actual y los que siguen.
- **Ordenar:** arrastra el asidero de cada tema (con mouse o con el dedo) o usa las flechas del teclado.
- **Reproducir:** completa, en aleatorio (activa ese modo) o desde cualquier tema. Mientras suena una lista puedes explorar la biblioteca sin perder la cola.

- **Duplicar:** crea otra lista tuya con los mismos temas.

### Listas de MiTube

Son listas compartidas que todos los usuarios ven en su propia sección. Cualquiera puede reproducirlas y llevárselas con «Copiar a mis listas»; esa copia es privada y se edita como cualquier otra. Solo un administrador puede editar, renombrar o eliminar las compartidas.

Se cargan desde un JSON con los id de los temas:

```json
{"listas": [{"clave": "para-bailar", "nombre": "Para bailar", "descripcion": "Ritmo sin pausa.", "temas": [12, 48, 7]}]}
```

```bash
# Ver qué haría, sin escribir nada
docker exec -i mitube python import_listas.py - --probar < listas.json
# Importar
docker exec -i mitube python import_listas.py - < listas.json
```

La `clave` identifica la lista: si vuelves a importar, se actualiza sin duplicarse. Las listas que un administrador editó o eliminó se respetan, salvo con `--forzar`. Los id inexistentes se informan y se omiten; las listas que no vienen en el archivo no se tocan.

Límites: 100 listas por usuario y 1,000 temas por lista; un tema aparece una sola vez en cada lista. Al borrar un tema o un usuario, sus entradas en las listas se borran también.

## Importación masiva (con fusión de modalidades)

```bash
python import_media.py /ruta/a/tu/musica --genre "Rock"
# o el atajo preconfigurado (videos primero, luego audios):
bash import_all.sh
```

Recorre la carpeta recursivamente (videos primero), valida cada archivo (extensión, magic bytes, ffprobe), evita duplicados por hash SHA-256, extrae la rendition de audio de los videos y lee metadatos de las etiquetas.

**Cada canción aparece UNA sola vez en la lista** aunque exista en dos archivos. La coincidencia por título+artista (ignora mayúsculas, también en letras como Ñ o Á, pero distingue acentos) fusiona modalidades:

| Situación | Resultado |
|---|---|
| Llega el video de un tema que ya existe solo-audio | El video se **adjunta** al tema (se conserva el audio original) |
| Llega el audio original de un tema cuyo audio fue extraído del video | El audio original **reemplaza** al extraído |
| Llega la misma modalidad que ya existe | Se descarta como duplicado (409 en la web) |
| Archivo idéntico byte a byte (hash) | Se descarta como duplicado exacto |

Si tu biblioteca son videos de los que tú mismo extraes el audio, basta con importar la carpeta de videos: el portal extrae el audio automáticamente y ambas renditions comparten exactamente la misma pista, por lo que el switch Audio/Video conmuta sin desvío perceptible. Si además importas tus audios extraídos, se fusionan sin duplicar. La misma lógica aplica en la subida del panel admin.

## Pruebas

```bash
pip install -r requirements-dev.txt
# Estas arrancan su propio servidor con datos desechables:
python -m pytest tests/ -v --ignore tests/test_portal.py
# Esta usa un servidor ya arrancado, con el contenido de make_samples.py:
ADMIN_INITIAL_PASSWORD='TuClaveSegura#2026' python -m pytest tests/test_portal.py -v
```

Las del orden de reproducción (`tests/cola.test.mjs`) usan Node 20 o posterior; si no está instalado, se omiten.

Cubren: modos de reproducción, tema inicial al azar, listas de reproducción y su aislamiento entre usuarios, listas compartidas e importador, análisis de ritmo, audio para la pantalla apagada, enlaces firmados y copias para el televisor, archivos de la interfaz y su versión, migración desde el esquema anterior, subidas entre sistemas de archivos, almacenamiento lento o con fallas, archivos ausentes, búsqueda con 26,000 temas, una prueba por cada defensa de seguridad, registro/login/logout, espera tras 5 intentos fallidos, 403 de admin para usuarios normales, Range Requests (206/416), Content-Disposition, escape de LIKE, intentos de inyección SQL, rechazo de subida por magic bytes y protecciones del panel admin.

## Estructura

```
media-portal/
├── server/            # FastAPI: main, database, security, limites, red, media_processing, listas, ritmo, fondo, enlaces, copias, estaticos, routers/
├── static/            # index.html, css/app.css, js/ (app, player, cola, pantalla, televisor, cast, enlaces, playlists, trackrow, admin, api, ui, pwa, visuales/), sw.js, icons/
├── media/             # video/, audio/, covers/ (archivos con nombre UUID)
├── tests/             # pytest y Node
├── seed.py            # admin inicial
├── import_media.py    # importador masivo CLI
├── import_listas.py   # importador de las Listas de MiTube
├── make_samples.py    # contenido de demostración sintético
└── server/schema.sql  # esquema SQLite (idempotente)
```

## Seguridad implementada

- Contraseñas con **argon2id**; política robusta validada en frontend y backend.
- Sesiones server-side de 256 bits (SHA-256 en BD): caducan tras 24 h sin uso o 30 días en total; token nuevo en cada login (anti session-fixation). Cambiar o restablecer la contraseña cierra las demás sesiones, y suspender a un usuario las cierra todas.
- El navegador guarda la sesión en una cookie `HttpOnly`, `SameSite=Lax` y `Secure` bajo HTTPS: JavaScript no puede leerla y el token nunca aparece en una URL. Toda petición que modifica datos con la cookie exige la cabecera `X-Requested-With: MiTube` (anti-CSRF). Los scripts usan `Authorization: Bearer` con el token que devuelve el login.
- Enlaces para el televisor firmados con HMAC-SHA256: un archivo, solo lectura, con caducidad y ligados a la sesión que los pidió. Ninguna otra ruta los acepta y solo ellos llevan CORS.
- Espera progresiva por cuenta e IP: tras 5 intentos fallidos, 1 minuto, y el doble con cada fallo adicional hasta 15. Quien falla desde otra IP no bloquea al titular. Un tope global por cuenta frena los ataques repartidos entre muchas IP. Una cuenta inexistente responde igual que una real.
- 100% SQL parametrizado; la búsqueda trata `%` y `_` como texto; orden por lista blanca.
- Autorización por rol verificada en backend en cada endpoint admin (403 real, no solo UI).
- **Registro público activable/desactivable** desde el panel admin (pestaña Usuarios): al desactivarlo, la pantalla de acceso oculta "Crear cuenta" y el backend rechaza los registros con 403; los administradores siguen creando cuentas desde el panel. Las instalaciones nuevas nacen con el registro cerrado; al actualizar se respeta el valor guardado. Persistido en la tabla `settings`.
- Subidas: sesión y rol verificados **antes** de leer el cuerpo, tamaño contado aunque no venga `Content-Length`, lista blanca de extensiones + **magic bytes** + validación ffprobe + renombrado UUID + límite de tamaño + hash anti-duplicados. FFmpeg siempre con lista de argumentos (nunca `shell=True`), limitado en formatos, protocolos, memoria, tiempo y tamaño de salida.
- Anti path-traversal redundante: el cliente solo envía IDs; las rutas de BD se re-validan contra `media/` con `Path.resolve()`.
- Rate limiting en login/registro/descargas y tope de 256 KB para el resto de las peticiones; cabeceras `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy` y CSP en HTML.
- Frontend sin `innerHTML` con datos (solo `textContent`/`createElement`); errores amigables con el detalle técnico solo en el log del servidor.

## Docker

Imagen multi-arquitectura (**amd64 y arm64** — sirve en Jetson/Raspberry Pi) publicada en GHCR con cada push vía GitHub Actions: `ghcr.io/barraman/mitube:latest`.

```bash
# Con la imagen publicada
mkdir -p data media
ADMIN_INITIAL_PASSWORD='TuClave#Segura' docker compose up -d

# O construyendo localmente
docker compose up -d --build
```

- La BD persiste en `./data/portal.db` (variable `MITUBE_DB`) y la biblioteca en `./media` — puedes montar ahí un NFS de tu NAS.
- Si el almacenamiento es CIFS y aparecen errores `Stale file handle`, móntalo con `noserverino`. El portal reintenta esas operaciones y, si persisten, responde 503 «error de almacenamiento» en lugar de rechazar el archivo como inválido.
- Si falta el archivo de un tema, la API responde 404 y el reproductor prueba la otra modalidad (audio o video); si tampoco está, avisa y pasa al siguiente. Tras 25 ausentes seguidos se detiene.
- Al borrar el último tema de un artista o de un álbum desde el panel admin, también se quitan ese artista y ese álbum.
- FFmpeg va fijado dentro de la imagen; no hay dependencias del host.
- El contenedor corre como usuario sin privilegios, sin capacidades de Linux y con el sistema de archivos en solo lectura; solo escribe en `/data`, `/app/media` y `/tmp`. Expone el puerto **9000**.
- Si publicas el portal con Cloudflare Tunnel u otro proxy, define `MITUBE_PROXIES_CONFIABLES` con la IP desde la que llega al contenedor. Sin ella, todos los visitantes comparten los límites de una sola IP. El valor en uso aparece en el log al arrancar; las cabeceras `CF-Connecting-IP` y `X-Forwarded-For` de cualquier otro origen se ignoran.
- Importación masiva dentro del contenedor: `docker exec -it mitube python import_media.py /app/media/entrada`.

### Actualizar desde una versión anterior

1. Respalda la base de datos (`data/portal.db`) con el contenedor detenido.
2. Actualiza la imagen y reinicia. La migración solo agrega tablas e índices.
3. Cada usuario debe iniciar sesión otra vez, una sola vez: las sesiones anteriores se cierran porque su token viajaba en las URL.
4. Si usas un CDN, purga su caché de `/js` y `/css` una última vez. Desde esta versión, cada actualización usa URL nuevas.
5. Si usas nginx, vuelve a copiar `deploy/nginx-mitube.conf`: ahora la aplicación entrega todos los archivos.

Para volver atrás basta con usar la imagen anterior sobre la misma base de datos: ignora las tablas nuevas y las listas se conservan.

## Despliegue en producción con nginx

El directorio `deploy/` incluye la configuración lista:

```bash
# 1. Instalar el proyecto en /opt/mitube
sudo useradd -r -s /usr/sbin/nologin mitube
sudo mkdir -p /opt/mitube && sudo cp -r . /opt/mitube && cd /opt/mitube
sudo -u mitube python3 -m venv .venv
sudo -u mitube .venv/bin/pip install -r requirements.txt
sudo -u mitube ADMIN_INITIAL_PASSWORD='TuClave#Segura' .venv/bin/python seed.py

# 2. Importar tu biblioteca (como tu usuario, con acceso a ~/inventario)
python import_media.py ~/inventario/multimedia/audio
python import_media.py ~/inventario/multimedia/video
sudo chown -R mitube:mitube /opt/mitube/media /opt/mitube/portal.db*

# 3. Servicio systemd
sudo cp deploy/mitube.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now mitube

# 4. nginx + HTTPS
sudo cp deploy/nginx-mitube.conf /etc/nginx/sites-available/mitube.conf
# Edita server_name en el archivo, luego:
sudo ln -s /etc/nginx/sites-available/mitube.conf /etc/nginx/sites-enabled/
sudo apt install certbot python3-certbot-nginx && sudo certbot --nginx -d mitube.tudominio.mx
sudo nginx -t && sudo systemctl reload nginx
```

Detalles ya resueltos en la configuración incluida:

- nginx entrega todo el tráfico a uvicorn en `127.0.0.1:9000` (uvicorn nunca queda expuesto).
- `proxy_buffering off` + `proxy_request_buffering off`: el streaming con Range Requests y las subidas fluyen sin buffering a disco.
- `client_max_body_size 520m` para las subidas del panel admin (el límite de la app es 500 MB).
- `MITUBE_PROXIES_CONFIABLES=127.0.0.1` en la unidad systemd y `--no-proxy-headers` en uvicorn: la app toma la IP real del `X-Forwarded-For` de nginx y de nadie más.
- nginx agrega HSTS; la app pone CSP, `Permissions-Policy`, `nosniff`, `X-Frame-Options` y `Referrer-Policy`; la cookie de sesión lleva `Secure` automáticamente bajo HTTPS.
- Unidad systemd endurecida: usuario sin privilegios, `NoNewPrivileges`, `ProtectSystem=full`, `PrivateTmp`.

## fail2ban (capa extra sobre nginx)

El directorio `deploy/fail2ban/` incluye filtros y jails listos:

```bash
sudo apt install fail2ban
sudo cp deploy/fail2ban/filter.d/*.conf /etc/fail2ban/filter.d/
sudo cp deploy/fail2ban/jail.d/mitube.local /etc/fail2ban/jail.d/
# Ajusta ignoreip en mitube.local a tu red local antes de recargar
sudo fail2ban-client reload
sudo fail2ban-client status mitube-auth
```

Jails incluidos:

- **mitube-auth**: fuerza bruta contra `/api/auth/login|register` (respuestas 401/423/429). 8 intentos en 10 min → ban de 1 h, con ban incremental hasta 1 semana. Complementa la espera progresiva de la app: la app protege la cuenta, fail2ban corta la IP en el firewall.
- **mitube-probe**: escaneo de la API — rachas de 403 sobre `/api/admin` (sondeo del panel) y de 404 sobre `/api/` (enumeración de rutas). 20 en 5 min → ban de 30 min.
- **recidive**: reincidentes de cualquier jail → ban de 1 semana en todos los puertos.

Los filtros están validados contra el formato `combined` de nginx (el predeterminado). Para probarlos con tu log real: `sudo fail2ban-regex /var/log/nginx/access.log /etc/fail2ban/filter.d/mitube-auth.conf`.
