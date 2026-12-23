# MiTube — Media Portal (YouTube Music style)

![Tests](https://github.com/BarraMan/MiTube/actions/workflows/tests.yml/badge.svg)

**English** · [Español](README.md)

Responsive music and video playback portal featuring a **real-time Audio/Video switch**, cinema mode, autoplay queue, beat-driven animations, private and shared playlists, installable app, global search, downloads, and an admin panel. FastAPI + SQLite backend; vanilla HTML/CSS/JS dark-mode frontend.

## Screenshots

| Playing video | Audio mode (same track, no interruption) |
|---|---|
| ![Player in video mode](docs/player-video.png) | ![Player in audio mode with cover art](docs/player-audio.png) |

| Admin panel | Mobile |
|---|---|
| ![Admin panel](docs/admin.png) | ![Mobile view](docs/mobile.png) |

## Requirements

- Python 3.11+
- FFmpeg and ffprobe on the PATH (`sudo apt install ffmpeg`)

## Install and run

```bash
cd media-portal
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# 1. Create the initial admin (the DB initializes itself)
ADMIN_INITIAL_PASSWORD='YourSecureKey#2026' python seed.py
# If you omit the variable, a random password is generated and shown ONCE.

# 2. (Optional) Generate demo content
python make_samples.py

# 3. Start the server
python -m uvicorn server.main:app --host 0.0.0.0 --port 9000 --no-proxy-headers
```

Open `http://localhost:9000` in your browser.

| Variable | Purpose | Default |
|---|---|---|
| `MITUBE_DB` | Database file | `portal.db` in the project |
| `MITUBE_MEDIA` | Media folder | `media/` in the project |
| `MITUBE_RITMO_MAX_MB` | Size cap for the rhythm analysis cache, next to the database | `256` |
| `MITUBE_FONDO_MAX_MB` | Size cap for the screen-off audio cache, next to the database | `512` |
| `MITUBE_COPIAS` | Folder for the TV copies; must be outside the media folder | `copias/` in the project |
| `MITUBE_COPIAS_MAX_MB` | Size cap for those copies; when full, the least recently used ones go first | `10240` |
| `MITUBE_COPIAS_PRECALENTAR` | With `1`, prepares the whole library in advance | `0` |
| `MITUBE_PROXIES_CONFIABLES` | Trusted proxies: IPs or CIDRs (comma-separated) of the reverse proxy or tunnel | empty: none |
| `TMPDIR` | Upload temporary files; needs room for twice the largest file | `/tmp` |

## Player and animations

Click or tap the video or cover art to pause and resume; the space bar works too.

In fullscreen, the controls sit on top of the video or cover. They hide after 3 seconds without activity and return when you move the mouse, tap or use the keyboard; they stay while paused. On phones, the first tap only shows them. Keys: space (pause), ← and → (5 seconds), ↑ and ↓ (volume), F (enter and leave) and Esc (leave). iPhone does not offer fullscreen for regular elements: there the player covers the window and Safari's bar may remain visible; it does not appear in the installed app.

When there is no video, the cover stays in front while an animation using its colors moves behind it: **Espectrógrafo** (spectrum), **Doppler**, **Fractal**, **Nebulosa** (nebula) or **Siluetas bailando** (dancing silhouettes). The "Animación" selector pins one, turns them off with "Ninguna", or leaves the default **Carrusel**, which changes with every track and every 45 seconds. The browser remembers the choice. Animations stop on pause and in hidden tabs, and barely move when the system asks for reduced motion.

The rhythm comes from the real audio: once per track and at low priority, the server uses FFmpeg to compute the level of 7 bands 25 times per second (`GET /api/tracks/{id}/ritmo`) and stores it in `ritmo/`, next to the database. That folder can be deleted; it is generated again. Until the analysis is ready, the animation moves gently.

To add another animation, create its module in `static/js/visuales/` and register it in `index.js`.

## Playback modes and opening track

On either side of the playback buttons, in fullscreen too:

- **Shuffle (Aleatorio):** shuffles what is left of the queue and repeats nothing until it runs out. Turning it off resumes the original order from the current track.
- **Repeat (Repetir):** off, the whole queue or this track only. With the whole queue and shuffle, every round is shuffled again and does not start with the track that closed the previous one. While repeating a track, "next" still moves on.

The queue is the open playlist or the whole library with the chosen filter, search and order, not just the visible page. "Previous" goes back through what was actually played. The browser remembers both modes, and they work the same with the screen off and on the TV.

When MiTube opens, a random track from the whole library is ready and paused. It does not count as a play or show on the lock screen until you press play. Tracks without a file are skipped, and so are those with "audiolibro" or "audiobook" in their genre, title, artist or album.

Repeats count like any other play: one per user and track every 5 minutes.

## With the screen off or in another app

Mobile browsers pause `<video>` when the page is hidden, but not `<audio>`. When that happens, the sound moves to an `<audio>` element at the same second, continues from track to track and returns to the video when you come back. Anything paused by the user, a call or another app is not resumed automatically.

- **What plays:** if the track's audio was extracted from the video, that file. If it is a separate recording, its length or timing may differ, so the video's own audio is used: the server extracts it with FFmpeg the first time (`GET /api/stream/{id}/fondo`; answers 202 while preparing it) and stores it in `fondo/`, next to the database. That folder can be deleted. The video file is not played in `<audio>` because Chrome for Android pauses that too. Tracks that start with the screen off use the track's audio.
- **Android:** with the page hidden, the next track is prepared in a second `<audio>` before the current one ends, so the lock-screen controls are not lost in between.
- **iPhone:** the system may close the installed app's audio when a track ends; the next one starts a fraction of a second before the end.
- **Video without a picture:** if the device cannot show a video (for example, AV1 on an iPhone without a decoder), only the audio plays and a notice appears.

## Cast to a TV

The cast button appears next to the controls only if the browser finds a target: **Google Cast** in Chrome (Android and desktop) and **AirPlay** in Safari (iPhone, iPad and Mac). Whatever is playing continues on the device until the TV has it ready. MiTube controls pause, position, volume and track changes; when casting stops, the track stays paused at the same second. With Google Cast, the TV holds the next tracks that are already prepared (up to 20 in total) and keeps going even if the phone locks. Mode and playlist changes reach its queue too; if the TV does not report the full queue, the track reloads at the same second with a brief gap. While the phone is suspended, repeating the whole queue loops over the tracks the TV already has.

- **Requirements:** HTTPS with a valid certificate, and a TV that can open MiTube's address by itself. If another access layer sits in front (a proxy or tunnel login), it must let `/api/tv/` through.
- **TVs:** those with Google Cast (Google TV, Android TV and some recent LG and Samsung models) or AirPlay (many LG, Samsung, Sony and Roku models since 2018 or 2019). It depends on the model. Roku has no Google Cast. A TV with neither can use a Chromecast, a Google TV device or an Apple TV.
- **Signed links:** the TV does not have the session, so it gets a link that opens a single file of a single track, read-only. It expires after 6 hours plus the track's length and stops working when the session is closed or the user is disabled. MiTube does not write it to its log, but a proxy or tunnel may record it in its own.
- **Compatible copies:** if the original is not H.264 (up to High 4.1) with AAC, an MP4 copy of up to 720p is prepared while "Preparando para el televisor" (preparing for the TV) and its progress are shown. They run one at a time, at low priority, and are cancelled when nobody is waiting. Originals are never modified. If there is no room or the video is damaged, the audio is cast instead.
- **Where they go:** in `MITUBE_COPIAS`. The database stores relative paths: to move the folder, copy it and change the variable. It can also be deleted. In Docker it is the `copias` volume; without it, and with a read-only container, compatible originals and audio still work.
- **Preparing the whole library** (`MITUBE_COPIAS_PRECALENTAR=1`) starts with the most played tracks and stops at the cap. It can keep the CPU busy for days.
- **Google:** the button downloads the Google Cast SDK the first time it is tapped, not before. AirPlay uses no third-party code.

## Install as an app

Over HTTPS (or on `localhost`), the portal suggests installing itself with a notice that does not interrupt login or playback. On iPhone and iPad it shows the steps: Share → Add to Home Screen. "Ahora no" (not now) postpones it for 14 days; once installed, it does not appear. The lock screen shows the cover and controls.

Offline, the interface opens with a notice but there is no music: only interface files are stored on the device, never the API, media or session data.

## Playlists

Each user creates their own playlists and nobody else can see them, not even an administrator through the portal.

- **Add:** three-dot menu on any track → "Agregar a una lista…", or the button next to "Descargar tema actual".
- **Save the queue:** "Guardar la cola actual" button in the **Listas** tab. If it has more than 1,000 tracks, the current one and those that follow are saved.
- **Reorder:** drag a track's handle (mouse or touch) or use the arrow keys.
- **Play:** in order, shuffled (turns that mode on), or from any track. While a playlist is playing you can browse the library without losing the queue.

- **Duplicate:** creates another playlist of yours with the same tracks.

### MiTube playlists

These shared playlists are visible to every user in their own section. Anyone can play them and take a private, editable copy with "Copiar a mis listas". Only an administrator can edit, rename or delete the shared ones.

They are loaded from a JSON file with track ids:

```json
{"listas": [{"clave": "para-bailar", "nombre": "Para bailar", "descripcion": "Ritmo sin pausa.", "temas": [12, 48, 7]}]}
```

```bash
# Show what would happen without writing anything
docker exec -i mitube python import_listas.py - --probar < listas.json
# Import
docker exec -i mitube python import_listas.py - < listas.json
```

`clave` identifies the playlist: importing again updates it without duplicating. Playlists edited or deleted by an administrator are respected unless you pass `--forzar`. Missing ids are reported and skipped; playlists absent from the file are left alone.

Limits: 100 playlists per user and 1,000 tracks per playlist; a track appears once in each playlist. Deleting a track or a user also deletes the related playlist entries.

## Bulk import (with modality merging)

```bash
python import_media.py /path/to/your/music --genre "Rock"
# or the preconfigured shortcut (videos first, then audio):
bash import_all.sh
```

It walks the folder recursively (videos first), validates every file (extension, magic bytes, ffprobe), skips duplicates via SHA-256 hash, extracts the audio rendition from videos, and reads metadata from file tags.

**Each song appears ONCE in the list** even if it exists in two files. Title+artist matching (ignores case, including letters such as Ñ or Á, but keeps accents distinct) merges modalities:

| Situation | Result |
|---|---|
| A video arrives for a song that already exists audio-only | The video is **attached** to the track (original audio is kept) |
| The original audio arrives for a track whose audio was extracted from video | The original audio **replaces** the extracted one |
| The same modality arrives again | Discarded as duplicate (409 in the web UI) |
| Byte-identical file (hash) | Discarded as exact duplicate |

If your library consists of videos you extract audio from yourself, importing the video folder is enough: the portal extracts the audio automatically and both renditions share exactly the same track, so the Audio/Video switch flips with no perceptible drift. If you also import your extracted audio files, they merge without duplicating. The same logic applies to admin-panel uploads.

## Tests

```bash
pip install -r requirements-dev.txt
# These start their own server with throwaway data:
python -m pytest tests/ -v --ignore tests/test_portal.py
# This one uses a running server with the content from make_samples.py:
ADMIN_INITIAL_PASSWORD='YourSecureKey#2026' python -m pytest tests/test_portal.py -v
```

The playback-order tests (`tests/cola.test.mjs`) use Node 20 or later; they are skipped if it is not installed.

Coverage: playback modes, random opening track, playlists and their isolation between users, shared playlists and their importer, rhythm analysis, screen-off audio, signed links and TV copies, interface files and their versioning, migration from the previous schema, cross-filesystem uploads, slow or failing storage, missing files, search over 26,000 tracks, one test per security defense, register/login/logout, enforced wait after 5 failed attempts, 403 admin endpoints for regular users, Range Requests (206/416), Content-Disposition, LIKE escaping, SQL-injection attempts, magic-byte upload rejection, and admin-panel protections.

## Structure

```
media-portal/
├── server/            # FastAPI: main, database, security, limites, red, media_processing, listas, ritmo, fondo, enlaces, copias, estaticos, routers/
├── static/            # index.html, css/app.css, js/ (app, player, cola, pantalla, televisor, cast, enlaces, playlists, trackrow, admin, api, ui, pwa, visuales/), sw.js, icons/
├── media/             # video/, audio/, covers/ (UUID-named files)
├── tests/             # pytest and Node
├── seed.py            # initial admin
├── import_media.py    # bulk import CLI
├── import_listas.py   # MiTube playlists importer
├── make_samples.py    # synthetic demo content
└── server/schema.sql  # SQLite schema (idempotent)
```

## Security features

- Passwords hashed with **argon2id**; strong policy validated in both frontend and backend.
- Server-side 256-bit sessions (SHA-256 stored in DB): they expire after 24 h idle or 30 days in total; fresh token on every login (anti session-fixation). Changing or resetting a password closes the other sessions, and suspending a user closes all of them.
- The browser keeps the session in an `HttpOnly`, `SameSite=Lax` cookie (`Secure` under HTTPS): JavaScript cannot read it and the token never appears in a URL. Any cookie-authenticated request that modifies data requires the `X-Requested-With: MiTube` header (anti-CSRF). Scripts use `Authorization: Bearer` with the token returned by login.
- TV links signed with HMAC-SHA256: one file, read-only, with an expiry and tied to the session that requested them. No other route accepts them, and only they carry CORS headers.
- Progressive wait per account and IP: 1 minute after 5 failed attempts, doubling with each further failure up to 15. Failures from another IP do not lock out the owner. A global per-account cap slows down attacks spread across many IPs. A nonexistent account responds exactly like a real one.
- 100% parameterized SQL; search treats `%` and `_` as plain text; sort order via whitelist.
- Role-based authorization enforced in the backend on every admin endpoint (real 403, not just UI).
- **Public registration can be enabled/disabled** from the admin panel (Users tab): when disabled, the login screen hides "Create account" and the backend rejects registrations with 403; admins can still create accounts from the panel. New installations start with registration closed; upgrades keep the stored value. Persisted in the `settings` table.
- Uploads: session and role checked **before** reading the body, size counted even without `Content-Length`, extension whitelist + **magic bytes** + ffprobe validation + UUID renaming + size limit + anti-duplicate hashing. FFmpeg always invoked with argument lists (never `shell=True`), with limits on formats, protocols, memory, time, and output size.
- Redundant anti path-traversal: clients only send IDs; DB paths are re-validated against `media/` with `Path.resolve()`.
- Rate limiting on login/registration/downloads and a 256 KB cap on all other requests; `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy` headers and CSP on HTML.
- Frontend never uses `innerHTML` with data (only `textContent`/`createElement`); friendly errors with technical detail kept in server logs only.

## Docker

Multi-architecture image (**amd64 and arm64** — works on Jetson/Raspberry Pi) published to GHCR on every push via GitHub Actions: `ghcr.io/barraman/mitube:latest`.

```bash
# Using the published image
mkdir -p data media
ADMIN_INITIAL_PASSWORD='YourKey#Secure' docker compose up -d

# Or building locally
docker compose up -d --build
```

- The DB persists in `./data/portal.db` (`MITUBE_DB` variable) and the library in `./media` — you can mount an NFS share from your NAS there.
- If the storage is CIFS and you see `Stale file handle` errors, mount it with `noserverino`. The portal retries those operations and, if they persist, answers 503 "storage error" instead of rejecting the file as invalid.
- If a track's file is missing, the API answers 404 and the player tries the other rendition (audio or video); if that is missing too, it says so and moves on to the next track. It stops after 25 missing tracks in a row.
- Deleting the last track of an artist or album from the admin panel also removes that artist and album.
- FFmpeg is pinned inside the image; no host dependencies.
- The container runs as an unprivileged user, with no Linux capabilities and a read-only filesystem; it only writes to `/data`, `/app/media`, and `/tmp`. It exposes port **9000**.
- If you publish the portal through Cloudflare Tunnel or another proxy, set `MITUBE_PROXIES_CONFIABLES` to the IP it reaches the container from. Without it, all visitors share the limits of a single IP. The value in use is logged at startup; `CF-Connecting-IP` and `X-Forwarded-For` headers from any other source are ignored.
- Bulk import inside the container: `docker exec -it mitube python import_media.py /app/media/inbox`.

### Upgrading from a previous version

1. Back up the database (`data/portal.db`) with the container stopped.
2. Update the image and restart. The migration only adds tables and indexes.
3. Every user must sign in again, once: previous sessions are closed because their token travelled in URLs.
4. If you use a CDN, purge its cache for `/js` and `/css` one last time. From this version on, every update uses new URLs.
5. If you use nginx, copy `deploy/nginx-mitube.conf` again: the app now serves every file.

To roll back, run the previous image on the same database: it ignores the new tables, and playlists are kept.

## Production deployment with nginx

The `deploy/` directory ships ready-to-use configuration:

```bash
# 1. Install the project under /opt/mitube
sudo useradd -r -s /usr/sbin/nologin mitube
sudo mkdir -p /opt/mitube && sudo cp -r . /opt/mitube && cd /opt/mitube
sudo -u mitube python3 -m venv .venv
sudo -u mitube .venv/bin/pip install -r requirements.txt
sudo -u mitube ADMIN_INITIAL_PASSWORD='YourKey#Secure' .venv/bin/python seed.py

# 2. Import your library (as your own user, with access to your folders)
python import_media.py ~/inventario/multimedia/video
python import_media.py ~/inventario/multimedia/audio
sudo chown -R mitube:mitube /opt/mitube/media /opt/mitube/portal.db*

# 3. systemd service
sudo cp deploy/mitube.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now mitube

# 4. nginx + HTTPS
sudo cp deploy/nginx-mitube.conf /etc/nginx/sites-available/mitube.conf
# Edit server_name in the file, then:
sudo ln -s /etc/nginx/sites-available/mitube.conf /etc/nginx/sites-enabled/
sudo apt install certbot python3-certbot-nginx && sudo certbot --nginx -d mitube.yourdomain.com
sudo nginx -t && sudo systemctl reload nginx
```

Details already handled by the shipped configuration:

- nginx sends all traffic to uvicorn at `127.0.0.1:9000` (uvicorn is never exposed).
- `proxy_buffering off` + `proxy_request_buffering off`: Range-Request streaming and uploads flow without disk buffering.
- `client_max_body_size 520m` for admin uploads (the app limit is 500 MB).
- `MITUBE_PROXIES_CONFIABLES=127.0.0.1` in the systemd unit and `--no-proxy-headers` on uvicorn: the app takes the real client IP from nginx's `X-Forwarded-For` and from nobody else.
- nginx adds HSTS; the app sets CSP, `Permissions-Policy`, `nosniff`, `X-Frame-Options` and `Referrer-Policy`; the session cookie automatically carries `Secure` under HTTPS.
- Hardened systemd unit: unprivileged user, `NoNewPrivileges`, `ProtectSystem=full`, `PrivateTmp`.

## fail2ban (extra layer on top of nginx)

The `deploy/fail2ban/` directory includes ready-made filters and jails:

```bash
sudo apt install fail2ban
sudo cp deploy/fail2ban/filter.d/*.conf /etc/fail2ban/filter.d/
sudo cp deploy/fail2ban/jail.d/mitube.local /etc/fail2ban/jail.d/
# Adjust ignoreip in mitube.local to your local network before reloading
sudo fail2ban-client reload
sudo fail2ban-client status mitube-auth
```

Included jails:

- **mitube-auth**: brute force against `/api/auth/login|register` (401/423/429 responses). 8 attempts in 10 min → 1 h ban, incremental up to 1 week. Complements the app's progressive wait: the app protects the account, fail2ban cuts the IP at the firewall.
- **mitube-probe**: API scanning — bursts of 403 on `/api/admin` (panel probing) and 404 on `/api/` (route enumeration). 20 in 5 min → 30 min ban.
- **recidive**: repeat offenders from any jail → 1-week ban on all ports.

Filters are validated against nginx's default `combined` log format. To test them against your real log: `sudo fail2ban-regex /var/log/nginx/access.log /etc/fail2ban/filter.d/mitube-auth.conf`.
