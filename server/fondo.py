"""Pista de audio de un video, para seguir escuchándolo con la pantalla apagada.

Los navegadores móviles pausan el video al ocultarse la página y Chrome para Android
también pausa un <audio> si su archivo contiene imagen. Hace falta un archivo solo de
audio con la misma línea de tiempo: si el audio del tema se extrajo del video, es ese; si
es una grabación aparte, aquí se separa la del video. Si ya es AAC se copia; si no, se
convierte, porque el Opus en MP4 no suena en todos los iPhone. Un único hilo hace el
trabajo, con la prioridad más baja, y el resultado se guarda junto a la base de datos."""
import hashlib
import logging
import os
import queue
import threading
import time
from pathlib import Path

from .database import DB_PATH
from .media_processing import _ENTRADA_SEGURA, _ejecutar, borrar_medio, ffprobe_info, reintentar, safe_media_path
from .ritmo import REINTENTO_DEFINITIVO, REINTENTO_TEMPORAL, recortar

log = logging.getLogger("portal.fondo")

TIEMPO_LIMITE = 300
MAX_EN_ESPERA = 8

DIRECTORIO = DB_PATH.resolve().parent / "fondo"
try:
    MAX_CACHE = int(os.environ.get("MITUBE_FONDO_MAX_MB", "512")) * 1024 * 1024
except ValueError:
    log.warning("MITUBE_FONDO_MAX_MB no es un número; se usan 512 MB.")
    MAX_CACHE = 512 * 1024 * 1024

_candado = threading.Lock()
_pendientes: queue.Queue = queue.Queue(MAX_EN_ESPERA)
_en_curso: set[str] = set()
_fallidos: dict[str, float] = {}  # ruta -> momento en que se puede reintentar
_hilo: threading.Thread | None = None


def _archivo(rel: str) -> Path:
    return DIRECTORIO / f"{hashlib.sha256(rel.encode()).hexdigest()[:32]}.m4a"


def _separar(rel: str) -> None:
    video = safe_media_path(rel)
    reintentar(lambda: video.stat())
    info = ffprobe_info(video) or {}
    pista = next((s for s in info.get("streams", []) if s.get("codec_type") == "audio"), None)
    if pista is None:
        raise RuntimeError("el video no tiene audio")
    formato = ["-c:a", "copy"]
    # Si el sonido empieza después de la imagen, se completa con silencio: sin él, cada
    # navegador coloca el inicio donde quiere
    if pista.get("codec_name") != "aac" or float(pista.get("start_time") or 0) > 0.1:
        formato = ["-c:a", "aac", "-b:a", "160k", "-af", "aresample=async=1:first_pts=0"]
    DIRECTORIO.mkdir(exist_ok=True)
    final = _archivo(rel)
    parcial = final.with_suffix(".parcial")
    try:
        reintentar(lambda: _ejecutar(
            ["ffmpeg", "-y", "-nostdin", "-v", "error", "-threads", "1", *_ENTRADA_SEGURA, "-i", str(video),
             "-map", "0:a:0", *formato, "-map_metadata", "-1", "-movflags", "+faststart", "-f", "mp4",
             str(parcial)], timeout=TIEMPO_LIMITE, prioridad=19))
        parcial.replace(final)
    except BaseException:
        borrar_medio(parcial)
        raise
    recortar(DIRECTORIO, ".m4a", MAX_CACHE)


def _trabajar() -> None:
    while True:
        rel = _pendientes.get()
        espera = None
        try:
            inicio = time.monotonic()
            _separar(rel)
            log.info("Pista de fondo lista en %.1f s: %s", time.monotonic() - inicio, rel)
        except (FileNotFoundError, ValueError):
            espera = REINTENTO_DEFINITIVO
            log.warning("Sin pista de fondo, falta el archivo: %s", rel)
        except OSError:
            espera = REINTENTO_TEMPORAL
            log.exception("Sin pista de fondo, falló el almacenamiento: %s", rel)
        except Exception:
            espera = REINTENTO_DEFINITIVO
            log.exception("No se pudo separar el audio de %s", rel)
        finally:
            with _candado:
                _en_curso.discard(rel)
                if espera:
                    while len(_fallidos) >= 1000:
                        _fallidos.pop(next(iter(_fallidos)))
                    _fallidos[rel] = time.monotonic() + espera


def obtener(rel: str) -> tuple[Path | None, bool]:
    """Devuelve (archivo, pendiente) sin esperar el trabajo ni tocar los medios."""
    global _hilo
    archivo = _archivo(rel)
    try:
        os.utime(archivo)  # recién usado: será de los últimos en salir de la caché
        return archivo, False
    except FileNotFoundError:
        pass
    except OSError:
        log.exception("No se pudo leer %s", archivo)
        return None, False
    with _candado:
        if _fallidos.get(rel, 0) > time.monotonic():
            return None, False
        if rel not in _en_curso and not archivo.exists():  # pudo terminar mientras tanto
            if _hilo is None:
                _hilo = threading.Thread(target=_trabajar, name="fondo", daemon=True)
                _hilo.start()
            try:
                _pendientes.put_nowait(rel)
                _en_curso.add(rel)
            except queue.Full:
                pass  # el navegador vuelve a preguntar
    return None, True
