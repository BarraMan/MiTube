"""Panel de administración: CRUD de usuarios, géneros y biblioteca (solo rol admin)."""
import logging
import os
import shutil
import sqlite3
import tempfile
from pathlib import Path

import anyio
from fastapi import APIRouter, Depends, Form, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.routing import APIRoute
from pydantic import BaseModel, Field
from starlette.exceptions import HTTPException as ErrorHTTP

from .. import copias
from ..database import execute, get_setting, q, q1, set_setting, transaccion
from ..library import (
    AUDIO_UPGRADED, CREATED, DUP_FILE, DUP_MODALITY, VIDEO_ATTACHED,
    borrar_huerfanos, get_or_create_album, get_or_create_artist, ingest,
)
from ..media_processing import (
    ALLOWED_IMAGE_EXT, ALLOWED_MEDIA_EXT, MAX_COVER_BYTES, MAX_UPLOAD_BYTES,
    borrar_medio, ffprobe_info, magic_matches_extension, safe_media_path,
)
from ..security import (
    EMAIL_RE, USERNAME_RE, admin_user, current_user, destroy_user_sessions, hash_password,
    validate_password_strength,
)

log = logging.getLogger("portal.admin")


RESERVA_DISCO = 200 * 1024 * 1024


def _exigir_espacio(bytes_subida: int) -> None:
    """La subida pasa por el temporal dos veces: recepción y copia validada."""
    if shutil.disk_usage(tempfile.gettempdir()).free < 2 * bytes_subida + RESERVA_DISCO:
        log.error("Espacio temporal insuficiente para una subida de %s bytes", bytes_subida)
        raise HTTPException(413, "No hay espacio suficiente en el servidor para esta subida.")


def _error_almacenamiento(e: OSError) -> HTTPException:
    log.error("Falló el almacenamiento durante una subida", exc_info=e)
    return HTTPException(503, "El almacenamiento no respondió bien y el archivo no se guardó. "
                              "No es un problema del archivo: intenta de nuevo.", headers={"Retry-After": "10"})


class RutaAdmin(APIRoute):
    """Verifica sesión y rol ANTES de leer el cuerpo. FastAPI recibe los archivos
    (y los escribe a disco) antes de evaluar las dependencias, así que sin esto
    cualquiera podría llenar el disco sin haber iniciado sesión."""

    def get_route_handler(self):
        original = super().get_route_handler()

        async def verificada(request: Request):
            await run_in_threadpool(lambda: admin_user(current_user(request)))
            if request.method == "POST" and self.path.endswith("/tracks"):
                await run_in_threadpool(_exigir_espacio, int(request.headers.get("content-length", 0)))
            try:
                return await original(request)
            except ErrorHTTP as e:
                # FastAPI convierte en 400 cualquier fallo al recibir el cuerpo, también los de disco
                if isinstance(e.__cause__, OSError):
                    raise _error_almacenamiento(e.__cause__) from e
                raise

        return verificada


router = APIRouter(prefix="/api/admin", tags=["admin"], dependencies=[Depends(admin_user)],
                   route_class=RutaAdmin)

# Hash, ffprobe y ffmpeg fuera del event loop y de uno en uno: el portal sigue
# respondiendo y dos subidas del mismo tema no pueden duplicarlo.
_procesamiento = anyio.CapacityLimiter(1)


# ---------- Usuarios ----------

class UserIn(BaseModel):
    username: str = Field(min_length=3, max_length=32)
    email: str = Field(min_length=5, max_length=254)
    password: str | None = None
    role: str = Field(default="user", pattern="^(user|admin)$")
    is_active: bool = True


@router.get("/users")
def list_users(admin=Depends(admin_user)):
    return [dict(r) for r in q(
        "SELECT id, username, email, role, is_active, failed_login_attempts, created_at "
        "FROM users ORDER BY id")]


@router.post("/users", status_code=201)
def create_user(data: UserIn, admin=Depends(admin_user)):
    if not USERNAME_RE.fullmatch(data.username):
        raise HTTPException(400, "Usuario inválido.")
    if not EMAIL_RE.fullmatch(data.email):
        raise HTTPException(400, "Correo inválido.")
    if not data.password:
        raise HTTPException(400, "La contraseña es obligatoria.")
    err = validate_password_strength(data.password)
    if err:
        raise HTTPException(400, err)
    if q1("SELECT id FROM users WHERE username = ? OR email = ?", (data.username, data.email)):
        raise HTTPException(409, "Usuario o correo ya existe.")
    try:
        uid = execute("INSERT INTO users (username, email, password_hash, role, is_active) VALUES (?,?,?,?,?)",
                      (data.username, data.email, hash_password(data.password), data.role, int(data.is_active)))
    except sqlite3.IntegrityError:
        raise HTTPException(409, "Usuario o correo ya existe.")
    return {"id": uid}


def _exigir_admin_vigente(admin_id: int) -> None:
    """Dentro de una transacción: quien actúa sigue siendo admin. Como nadie puede
    degradarse a sí mismo, siempre queda al menos un administrador activo, aunque
    dos admins intenten quitarse el rol mutuamente a la vez."""
    if q1("SELECT 1 FROM users WHERE id = ? AND role = 'admin' AND is_active = 1", (admin_id,)) is None:
        raise HTTPException(403, "Se requiere rol de administrador.")


@router.put("/users/{user_id}")
def update_user(user_id: int, data: UserIn, admin=Depends(admin_user)):
    target = q1("SELECT * FROM users WHERE id = ?", (user_id,))
    if target is None:
        raise HTTPException(404, "Usuario no encontrado.")
    if user_id == admin["id"] and (data.role != "admin" or not data.is_active):
        raise HTTPException(400, "No puedes suspenderte ni quitarte el rol admin a ti mismo.")
    if not USERNAME_RE.fullmatch(data.username) or not EMAIL_RE.fullmatch(data.email):
        raise HTTPException(400, "Usuario o correo inválido.")
    if data.password:
        err = validate_password_strength(data.password)
        if err:
            raise HTTPException(400, err)
    nuevo_hash = hash_password(data.password) if data.password else None
    dup = q1("SELECT id FROM users WHERE (username = ? OR email = ?) AND id != ?",
             (data.username, data.email, user_id))
    if dup:
        raise HTTPException(409, "Usuario o correo ya existe.")
    try:
        with transaccion():
            _exigir_admin_vigente(admin["id"])
            execute("UPDATE users SET username=?, email=?, role=?, is_active=? WHERE id=?",
                    (data.username, data.email, data.role, int(data.is_active), user_id))
            if nuevo_hash:
                execute("UPDATE users SET password_hash=? WHERE id=?", (nuevo_hash, user_id))
            if nuevo_hash or not data.is_active:
                # Conserva solo la sesión del admin si está cambiando su propia contraseña
                destroy_user_sessions(user_id, excepto=admin["session_id"])
    except sqlite3.IntegrityError:
        raise HTTPException(409, "Usuario o correo ya existe.")
    return {"ok": True}


@router.delete("/users/{user_id}")
def delete_user(user_id: int, admin=Depends(admin_user)):
    if user_id == admin["id"]:
        raise HTTPException(400, "No puedes eliminar tu propia cuenta.")
    with transaccion():
        _exigir_admin_vigente(admin["id"])
        if q1("SELECT id FROM users WHERE id = ?", (user_id,)) is None:
            raise HTTPException(404, "Usuario no encontrado.")
        execute("DELETE FROM users WHERE id = ?", (user_id,))  # sus sesiones y listas caen en cascada
    log.info("Usuario eliminado id=%s por admin=%s", user_id, admin["id"])
    return {"ok": True}


# ---------- Configuración del portal ----------

class SettingsIn(BaseModel):
    public_registration: bool


@router.get("/settings")
def get_settings(admin=Depends(admin_user)):
    return {"public_registration": get_setting("public_registration", "0") == "1"}


@router.put("/settings")
def update_settings(data: SettingsIn, admin=Depends(admin_user)):
    set_setting("public_registration", "1" if data.public_registration else "0")
    log.info("Registro público %s por admin=%s",
             "activado" if data.public_registration else "desactivado", admin["id"])
    return {"ok": True, "public_registration": data.public_registration}


# ---------- Géneros ----------

class GenreIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)


@router.post("/genres", status_code=201)
def create_genre(data: GenreIn, admin=Depends(admin_user)):
    name = data.name.strip()
    if not name:
        raise HTTPException(400, "Nombre vacío.")
    if q1("SELECT id FROM genres WHERE name = ?", (name,)):
        raise HTTPException(409, "El género ya existe.")
    return {"id": execute("INSERT INTO genres (name) VALUES (?)", (name,))}


@router.put("/genres/{genre_id}")
def update_genre(genre_id: int, data: GenreIn, admin=Depends(admin_user)):
    if q1("SELECT id FROM genres WHERE id = ?", (genre_id,)) is None:
        raise HTTPException(404, "Género no encontrado.")
    name = data.name.strip()
    if not name:
        raise HTTPException(400, "Nombre vacío.")
    if q1("SELECT id FROM genres WHERE name = ? AND id != ?", (name, genre_id)):
        raise HTTPException(409, "El género ya existe.")
    execute("UPDATE genres SET name = ? WHERE id = ?", (name, genre_id))
    return {"ok": True}


@router.delete("/genres/{genre_id}")
def delete_genre(genre_id: int, admin=Depends(admin_user)):
    used = q1("SELECT COUNT(*) AS n FROM tracks WHERE genre_id = ?", (genre_id,))
    if used and used["n"] > 0:
        raise HTTPException(409, f"No se puede borrar: {used['n']} temas usan este género.")
    execute("DELETE FROM genres WHERE id = ?", (genre_id,))
    return {"ok": True}


# ---------- Biblioteca ----------

def _receive_validated(file: UploadFile, allowed_ext: set[str], max_bytes: int) -> tuple[Path, str]:
    """Pasa un upload a archivo temporal validando extensión, tamaño y magic bytes."""
    ext = Path(file.filename or "").suffix.lower()
    if ext not in allowed_ext:
        raise HTTPException(400, f"Extensión no permitida: {ext or '(ninguna)'}")
    if file.size is not None and file.size > max_bytes:
        raise HTTPException(413, f"Archivo demasiado grande (máximo {max_bytes // 1024 ** 2} MB).")
    file.file.seek(0)
    if not magic_matches_extension(file.file.read(16), ext):
        raise HTTPException(400, "El contenido del archivo no coincide con su extensión.")
    file.file.seek(0)
    fd, tmp_name = tempfile.mkstemp(suffix=ext)
    try:
        with os.fdopen(fd, "wb") as tmp:
            shutil.copyfileobj(file.file, tmp, 1024 * 1024)
    except BaseException:
        borrar_medio(Path(tmp_name))
        raise
    return Path(tmp_name), ext


def _procesar_subida(media: UploadFile, cover: UploadFile | None, admin_id: int, **datos) -> dict:
    tmp = ctmp = cext = None
    try:
        tmp, ext = _receive_validated(media, ALLOWED_MEDIA_EXT, MAX_UPLOAD_BYTES)
        if cover and cover.filename:
            ctmp, cext = _receive_validated(cover, ALLOWED_IMAGE_EXT, MAX_COVER_BYTES)
        info = ffprobe_info(tmp)
        if info is None:
            raise HTTPException(400, "El archivo no es un medio válido (ffprobe lo rechazó).")
        tid, result = ingest(tmp, ext, info, cover_tmp=ctmp, cover_ext=cext, **datos)
        if result == DUP_FILE:
            raise HTTPException(409, "Este archivo ya existe en la biblioteca (duplicado exacto).")
        if result == DUP_MODALITY:
            raise HTTPException(409, "El tema ya existe con esa modalidad (no se duplica en la lista).")
        if tid is None:
            raise HTTPException(400, f"No se pudo procesar el archivo: {result}.")
        log.info("Ingesta id=%s (%s) por admin=%s", tid, result, admin_id)
        mensajes = {
            CREATED: "Tema creado.",
            VIDEO_ATTACHED: "Video adjuntado al tema existente (sin duplicar).",
            AUDIO_UPGRADED: "Audio original reemplazó al extraído del video.",
        }
        return {"id": tid, "result": result, "message": mensajes.get(result, result)}
    except OSError as e:
        raise _error_almacenamiento(e) from e
    finally:
        for p in (tmp, ctmp):
            if p is not None:
                borrar_medio(p)


@router.post("/tracks", status_code=201)
async def upload_track(
    media: UploadFile,
    title: str = Form(min_length=1, max_length=160),
    artist: str = Form(min_length=1, max_length=120),
    album: str = Form(default="", max_length=160),
    year: int | None = Form(default=None, ge=1900, le=2100),
    genre_id: int | None = Form(default=None, ge=1),
    cover: UploadFile | None = None,
    admin=Depends(admin_user),
):
    if genre_id and q1("SELECT id FROM genres WHERE id = ?", (genre_id,)) is None:
        raise HTTPException(400, "Género inexistente.")
    return await anyio.to_thread.run_sync(
        lambda: _procesar_subida(media, cover, admin["id"], title=title, artist=artist,
                                 album=album, year=year, genre_id=genre_id),
        limiter=_procesamiento)


class TrackEdit(BaseModel):
    title: str = Field(min_length=1, max_length=160)
    artist: str = Field(min_length=1, max_length=120)
    album: str = Field(default="", max_length=160)
    year: int | None = Field(default=None, ge=1900, le=2100)
    genre_id: int | None = Field(default=None, ge=1)


@router.put("/tracks/{track_id}")
def edit_track(track_id: int, data: TrackEdit, admin=Depends(admin_user)):
    if q1("SELECT id FROM tracks WHERE id = ?", (track_id,)) is None:
        raise HTTPException(404, "Tema no encontrado.")
    if data.genre_id and q1("SELECT id FROM genres WHERE id = ?", (data.genre_id,)) is None:
        raise HTTPException(400, "Género inexistente.")
    with transaccion():
        artist_id = get_or_create_artist(data.artist)
        album_id = get_or_create_album(data.album, artist_id, data.year)
        execute("UPDATE tracks SET title=?, artist_id=?, album_id=?, genre_id=?, year=? WHERE id=?",
                (data.title.strip(), artist_id, album_id, data.genre_id, data.year, track_id))
    return {"ok": True}


@router.delete("/tracks/{track_id}")
def delete_track(track_id: int, admin=Depends(admin_user)):
    with transaccion():
        row = q1("SELECT * FROM tracks WHERE id = ?", (track_id,))
        if row is None:
            raise HTTPException(404, "Tema no encontrado.")
        copias_tv = copias.archivos_de(track_id)
        execute("DELETE FROM tracks WHERE id = ?", (track_id,))
        borrar_huerfanos(row["artist_id"], row["album_id"])
    for archivo in copias_tv:
        borrar_medio(archivo)
    for col in ("video_path", "audio_path", "cover_path"):
        if row[col]:
            try:
                borrar_medio(safe_media_path(row[col]))
            except ValueError:
                log.error("Ruta insegura al borrar track=%s col=%s", track_id, col)
    log.info("Track eliminado id=%s por admin=%s", track_id, admin["id"])
    return {"ok": True}
