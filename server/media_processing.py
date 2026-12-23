"""Procesamiento multimedia: validación por magic bytes, ffprobe y extracción con FFmpeg.
Todas las invocaciones usan listas de argumentos (nunca shell=True)."""
import errno
import hashlib
import json
import logging
import os
import shutil
import subprocess
import time
import uuid
from pathlib import Path

from .database import MEDIA_DIR

try:
    import resource
except ImportError:  # Windows
    resource = None

log = logging.getLogger("portal.media")

VIDEO_DIR = MEDIA_DIR / "video"
AUDIO_DIR = MEDIA_DIR / "audio"
COVER_DIR = MEDIA_DIR / "covers"

ALLOWED_MEDIA_EXT = {".mp4", ".mp3", ".m4a", ".flac"}
ALLOWED_IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp"}
MAX_UPLOAD_BYTES = 500 * 1024 * 1024
MAX_COVER_BYTES = 15 * 1024 * 1024

# Un archivo hostil no debe abrir otras rutas o URL (listas HLS, concat...) ni
# quedarse con la máquina: solo contenedores admitidos y protocolo local.
_ENTRADA_SEGURA = ["-protocol_whitelist", "file", "-format_whitelist", "mov,mp3,flac,aac"]
_MAX_MEMORIA = 2 * 1024 ** 3
_MAX_SALIDA = 1024 ** 3

# Un NAS por CIFS puede invalidar un archivo recién creado: casi siempre basta reintentar
_ESTALE = getattr(errno, "ESTALE", 116)
_PAUSAS_ESTALE = (0.5, 1, 2)

# Firmas de tipo real (magic bytes)
_MAGIC = [
    (b"ID3", "mp3"),
    (b"\xff\xfb", "mp3"), (b"\xff\xf3", "mp3"), (b"\xff\xf2", "mp3"),
    (b"fLaC", "flac"),
    (b"\x89PNG", "png"),
    (b"\xff\xd8\xff", "jpg"),
    (b"RIFF", "webp"),  # se confirma con 'WEBP' en offset 8
]


def ensure_dirs() -> None:
    for d in (VIDEO_DIR, AUDIO_DIR, COVER_DIR):
        d.mkdir(parents=True, exist_ok=True)


def detect_magic(head: bytes) -> str | None:
    """Detecta el tipo real por firmas binarias. head = primeros 16 bytes."""
    if len(head) >= 12 and head[4:8] == b"ftyp":  # MP4 / M4A (ISO BMFF)
        return "mp4"
    for sig, kind in _MAGIC:
        if head.startswith(sig):
            if kind == "webp" and head[8:12] != b"WEBP":
                continue
            return kind
    return None


def magic_matches_extension(head: bytes, ext: str) -> bool:
    kind = detect_magic(head)
    if kind is None:
        return False
    mapping = {
        ".mp4": {"mp4"}, ".m4a": {"mp4"}, ".mp3": {"mp3"}, ".flac": {"flac"},
        ".jpg": {"jpg"}, ".jpeg": {"jpg"}, ".png": {"png"}, ".webp": {"webp"},
    }
    return kind in mapping.get(ext, set())


def safe_media_path(path_str: str) -> Path:
    """Chequeo redundante anti path-traversal: la ruta debe quedar dentro de media/."""
    p = (MEDIA_DIR / path_str).resolve()
    if p == MEDIA_DIR.resolve() or not p.is_relative_to(MEDIA_DIR.resolve()):
        raise ValueError("Ruta fuera del directorio de medios")
    return p


def reintentar(fn):
    """Ejecuta `fn` y la repite si el almacenamiento responde "stale file handle"."""
    for pausa in (*_PAUSAS_ESTALE, None):
        try:
            return fn()
        except OSError as e:
            if e.errno != _ESTALE or pausa is None:
                raise
            log.warning("Archivo obsoleto (ESTALE) en el almacenamiento; se reintenta en %s s", pausa)
            time.sleep(pausa)


def limitar(proc: subprocess.Popen, prioridad: int, max_salida: int = _MAX_SALIDA) -> None:
    """Baja la prioridad del proceso y le pone tope de memoria y de tamaño de archivo."""
    if hasattr(resource, "prlimit"):  # solo Linux
        try:
            os.setpriority(os.PRIO_PROCESS, proc.pid, prioridad)  # primero el portal
            resource.prlimit(proc.pid, resource.RLIMIT_AS, (_MAX_MEMORIA, _MAX_MEMORIA))
            resource.prlimit(proc.pid, resource.RLIMIT_FSIZE, (max_salida, max_salida))
        except ProcessLookupError:
            pass  # ya terminó


def _ejecutar(args: list[str], timeout: int, prioridad: int = 10) -> bytes:
    """Ejecuta ffmpeg/ffprobe con límites de memoria, tamaño de salida y tiempo."""
    with subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE) as proc:
        try:
            limitar(proc, prioridad)
            out, err = proc.communicate(timeout=timeout)
        except BaseException:
            proc.kill()
            raise
    if proc.returncode:
        if b"stale file handle" in err.lower():
            raise OSError(_ESTALE, "Archivo obsoleto en el almacenamiento", args[0])
        raise RuntimeError(f"código {proc.returncode}: {err[-500:].decode(errors='replace')}")
    return out


def ffprobe_info(path: Path) -> dict | None:
    """Valida el archivo con ffprobe. Devuelve info o None si no es media válido.
    Si lo que falla es el almacenamiento lanza OSError: el archivo puede estar bien."""
    try:
        out = reintentar(lambda: _ejecutar(
            ["ffprobe", "-v", "error", *_ENTRADA_SEGURA, "-print_format", "json",
             "-show_format", "-show_streams", str(path)], timeout=60))
        info = json.loads(out)
        if not info.get("streams"):
            return None
        return info
    except OSError:
        raise
    except Exception:
        log.exception("ffprobe falló para %s", path)
        reintentar(lambda: _leer_inicio(path))  # ¿de verdad se podía leer?
        return None


def _leer_inicio(path: Path) -> bytes:
    with open(path, "rb") as f:
        return f.read(16)


def has_video_stream(info: dict) -> bool:
    return any(
        s.get("codec_type") == "video" and s.get("disposition", {}).get("attached_pic", 0) != 1
        for s in info.get("streams", [])
    )


def duration_of(info: dict) -> float:
    try:
        return float(info.get("format", {}).get("duration", 0))
    except (TypeError, ValueError):
        return 0.0


def sha256_of(path: Path) -> str:
    return reintentar(lambda: _sha256(path))


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _run_ffmpeg(entrada: list[str], salida: list[str], out: Path) -> Path | None:
    """Procesa la entrada y devuelve `out`; si algo falla no deja archivos a medias.
    Los fallos del almacenamiento se lanzan como OSError."""
    try:
        reintentar(lambda: _ejecutar(
            ["ffmpeg", "-y", "-nostdin", "-v", "error", "-threads", "2",
             *_ENTRADA_SEGURA, *entrada, *salida, "-threads", "2", str(out)], timeout=600))
        if out.exists() and out.stat().st_size > 0:
            return out
        log.error("ffmpeg no generó %s", out.name)
    except OSError:
        borrar_medio(out)
        raise
    except Exception:
        log.exception("ffmpeg falló al generar %s", out.name)
    borrar_medio(out)
    return None


def extract_audio(video_path: Path) -> Path | None:
    """Extrae la rendition de audio (m4a) de un video."""
    out = AUDIO_DIR / f"{uuid.uuid4().hex}.m4a"
    return _run_ffmpeg(["-i", str(video_path)], ["-vn", "-acodec", "aac", "-b:a", "192k"], out)


def extract_cover_from_video(video_path: Path, at_second: float = 1.0) -> Path | None:
    out = COVER_DIR / f"{uuid.uuid4().hex}.jpg"
    try:
        return _run_ffmpeg(["-ss", str(at_second), "-i", str(video_path)],
                           ["-frames:v", "1", "-vf", "scale=640:-2"], out)
    except OSError:  # la portada es opcional: no vale perder la subida
        log.exception("No se pudo crear la portada %s", out.name)
        return None


def store_upload(tmp_path: Path, ext: str, kind: str) -> Path:
    """Mueve el archivo validado a su directorio final con nombre UUID.

    El temporal puede estar en otro sistema de archivos (media/ en un NAS): ahí
    no se puede renombrar, así que se copia a un oculto del directorio destino y
    se renombra al final. El nombre definitivo nunca apunta a un archivo a medias."""
    target_dir = {"video": VIDEO_DIR, "audio": AUDIO_DIR, "cover": COVER_DIR}[kind]
    final = target_dir / f"{uuid.uuid4().hex}{ext}"
    return reintentar(lambda: _guardar(tmp_path, final))


def _guardar(tmp_path: Path, final: Path) -> Path:
    try:
        tmp_path.replace(final)
        return final
    except OSError as e:
        if e.errno != errno.EXDEV:
            raise
    parcial = final.parent / f".subida-{final.name}"
    try:
        esperado = tmp_path.stat().st_size
        with open(tmp_path, "rb") as origen, open(parcial, "xb") as destino:
            shutil.copyfileobj(origen, destino, 1024 * 1024)
            destino.flush()
            os.fsync(destino.fileno())
        if parcial.stat().st_size != esperado:
            raise OSError(errno.EIO, "La copia quedó incompleta", str(parcial))
        parcial.replace(final)
    except BaseException:
        borrar_medio(parcial)
        raise
    tmp_path.unlink(missing_ok=True)
    return final


def borrar_medio(path: Path) -> None:
    """Borra un archivo de medios; si el almacenamiento falla queda en el log."""
    try:
        path.unlink(missing_ok=True)
    except OSError:
        log.exception("No se pudo borrar %s", path)


def rel_media(path: Path) -> str:
    return str(path.resolve().relative_to(MEDIA_DIR.resolve()))
