"""Streaming con HTTP Range Requests (206/416), descargas con Content-Disposition y portadas.
Los endpoints reciben solo IDs; las rutas físicas provienen de la BD y se re-validan
contra el directorio media/ (defensa redundante anti path-traversal)."""
import logging
import re
import time
import unicodedata
from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, Response, StreamingResponse
from starlette.requests import ClientDisconnect

from .. import fondo
from ..database import q1
from ..media_processing import reintentar, safe_media_path
from ..security import current_user

log = logging.getLogger("portal.stream")
router = APIRouter(prefix="/api", tags=["stream"])

CHUNK = 128 * 1024
REVISION = 10  # segundos entre comprobaciones del permiso durante una entrega larga
MIME = {".mp4": "video/mp4", ".m4a": "audio/mp4", ".mp3": "audio/mpeg",
        ".flac": "audio/flac", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
        ".png": "image/png", ".webp": "image/webp"}

RANGE_RE = re.compile(r"bytes=([0-9]{0,18})-([0-9]{0,18})")


def _existe(path: Path) -> bool:
    """Distingue "no está" (404) de "el almacenamiento no responde" (503)."""
    try:
        return reintentar(path.is_file)
    except OSError:
        log.exception("El almacenamiento no respondió para %s", path)
        raise HTTPException(503, "El almacenamiento no responde. Intenta de nuevo.", headers={"Retry-After": "10"})


def _resolve_track_file(track_id: int, kind: str) -> tuple[Path, dict]:
    if kind not in ("audio", "video"):
        raise HTTPException(400, "Tipo de medio inválido.")
    row = q1("SELECT * FROM tracks WHERE id = ?", (track_id,))
    if row is None:
        raise HTTPException(404, "Tema no encontrado.")
    rel = row["audio_path"] if kind == "audio" else row["video_path"]
    if not rel:
        raise HTTPException(404, "Este tema no tiene esa rendition.")
    try:
        path = safe_media_path(rel)
    except ValueError:
        log.error("Ruta insegura en BD para track=%s", track_id)
        raise HTTPException(404, "Archivo no disponible.")
    if not _existe(path):
        log.warning("Archivo faltante en disco: %s", path)
        raise HTTPException(404, "El archivo de este tema ya no está en el almacenamiento.")
    return path, dict(row)


def _pista_de_fondo(track_id: int) -> Path | None:
    """Audio con la línea de tiempo del video. None: se está preparando."""
    row = q1("SELECT video_path, audio_extracted FROM tracks WHERE id = ?", (track_id,))
    if row is None:
        raise HTTPException(404, "Tema no encontrado.")
    if row["audio_extracted"] or not row["video_path"]:
        return _resolve_track_file(track_id, "audio")[0]
    path, pendiente = fondo.obtener(row["video_path"])
    if path is None and not pendiente:
        raise HTTPException(404, "No se pudo separar el audio de este video.")
    return path


def _file_iter(path: Path, start: int, end: int, vigente=None):
    """Genera chunks del rango [start, end] sin cargar el archivo en memoria. Con
    `vigente` comprueba cada tanto que el permiso siga en pie y, si no, corta."""
    with reintentar(lambda: open(path, "rb")) as f:
        f.seek(start)
        remaining = end - start + 1
        revisado = time.monotonic()
        while remaining > 0:
            if vigente and time.monotonic() - revisado > REVISION:
                if not vigente():
                    log.info("Se corta una transmisión: el enlace dejó de valer")
                    raise ClientDisconnect  # el largo anunciado ya no se cumple
                revisado = time.monotonic()
            data = f.read(min(CHUNK, remaining))
            if not data:
                break
            remaining -= len(data)
            yield data


@router.get("/stream/{track_id}/{kind}")
def stream(track_id: int, kind: str, request: Request, user=Depends(current_user)):
    if kind == "fondo":
        path = _pista_de_fondo(track_id)
        if path is None:
            return Response(status_code=202, headers={"Retry-After": "2", "Cache-Control": "no-store"})
    else:
        path, _ = _resolve_track_file(track_id, kind)
    return servir(path, request, {"Cache-Control": "private, max-age=3600"})


def servir(path: Path, request: Request, cabeceras: dict, vigente=None) -> Response:
    """Entrega un archivo completo o el rango pedido (GET y HEAD)."""
    size = path.stat().st_size
    ctype = MIME.get(path.suffix.lower(), "application/octet-stream")
    base_headers = {"Accept-Ranges": "bytes", "X-Content-Type-Options": "nosniff", **cabeceras}

    def responder(start: int, end: int, status: int, extra: dict) -> Response:
        headers = {**base_headers, **extra, "Content-Length": str(end - start + 1)}
        if request.method == "HEAD":
            return Response(status_code=status, media_type=ctype, headers=headers)
        return StreamingResponse(_file_iter(path, start, end, vigente), status_code=status,
                                 media_type=ctype, headers=headers)

    range_header = request.headers.get("range")
    if not range_header:
        return responder(0, size - 1, 200, {})
    m = RANGE_RE.fullmatch(range_header.strip())
    if not m or (m.group(1) == "" and m.group(2) == ""):
        raise HTTPException(416, "Rango malformado.", headers={"Content-Range": f"bytes */{size}"})
    if m.group(1) == "":  # sufijo: bytes=-N (últimos N bytes)
        length = int(m.group(2))
        if length == 0:
            raise HTTPException(416, "Rango inválido.", headers={"Content-Range": f"bytes */{size}"})
        start, end = max(0, size - length), size - 1
    else:
        start = int(m.group(1))
        # Un final mayor que el archivo se recorta (RFC 9110)
        end = min(int(m.group(2)), size - 1) if m.group(2) else size - 1
    if start >= size or start > end:
        raise HTTPException(416, "Rango fuera de límites.", headers={"Content-Range": f"bytes */{size}"})
    return responder(start, end, 206, {"Content-Range": f"bytes {start}-{end}/{size}"})


def _safe_filename(name: str, ext: str) -> tuple[str, str]:
    """Nombre saneado (sin control chars ni separadores) + versión ASCII de respaldo."""
    name = "".join(c for c in name if c.isprintable() and c not in '/\\:*?"<>|')
    name = name.strip().strip(".")[:120] or "tema"
    ascii_name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode() or "tema"
    return f"{name}{ext}", f"{ascii_name}{ext}"


@router.get("/download/{track_id}/{kind}")
def download(track_id: int, kind: str, user=Depends(current_user)):
    path, row = _resolve_track_file(track_id, kind)
    artist = q1("SELECT name FROM artists WHERE id = ?", (row["artist_id"],))
    base = f"{artist['name'] if artist else 'Desconocido'} - {row['title']}"
    fname, ascii_fname = _safe_filename(base, path.suffix)
    disposition = f"attachment; filename=\"{ascii_fname}\"; filename*=UTF-8''{quote(fname)}"
    size = path.stat().st_size
    return StreamingResponse(
        _file_iter(path, 0, size - 1),
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": disposition,
            "Content-Length": str(size),
            "X-Content-Type-Options": "nosniff",
        },
    )


def ruta_portada(track_id: int) -> Path:
    row = q1("SELECT cover_path FROM tracks WHERE id = ?", (track_id,))
    if row is None or not row["cover_path"]:
        raise HTTPException(404, "Sin portada.")
    try:
        path = safe_media_path(row["cover_path"])
    except ValueError:
        raise HTTPException(404, "Sin portada.")
    if not _existe(path):
        raise HTTPException(404, "Sin portada.")
    return path


@router.get("/cover/{track_id}")
def cover(track_id: int, user=Depends(current_user)):
    path = ruta_portada(track_id)
    return FileResponse(path, media_type=MIME.get(path.suffix.lower(), "image/jpeg"),
                        headers={"Cache-Control": "private, max-age=86400"})
