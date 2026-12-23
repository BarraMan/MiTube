"""Envolvente rítmica de un tema para las animaciones del reproductor.

FFmpeg separa el audio en bandas y mide su energía 25 veces por segundo; Python
solo normaliza el resultado. Un único hilo hace los cálculos, con la prioridad más
baja: nunca compite con el portal ni con la reproducción. El resultado se guarda
junto a la base de datos.

Formato: byte 0 = número de bandas, byte 1 = muestras por segundo y después una
muestra tras otra, con un byte (0-255) por banda, de graves a agudos."""
import array
import hashlib
import logging
import os
import queue
import sys
import threading
import time
from pathlib import Path

from .database import DB_PATH
from .media_processing import _ENTRADA_SEGURA, _ejecutar, reintentar, safe_media_path

log = logging.getLogger("portal.ritmo")

HZ = 25
# Cortes en Hz: subgraves, bombo, bajo, medios bajos, voces, presencia y platillos
BANDAS = ((None, 90), (90, 180), (180, 350), (350, 700), (700, 1500), (1500, 3500), (3500, None))
FORMATO = 1  # al cambiar el cálculo se incrementa y la caché anterior deja de usarse
MAX_SEGUNDOS = 3600  # lo que siga en una mezcla más larga lleva movimiento suave
TIEMPO_LIMITE = 120
MAX_EN_ESPERA = 8
REINTENTO_TEMPORAL, REINTENTO_DEFINITIVO = 60, 3600

DIRECTORIO = DB_PATH.resolve().parent / "ritmo"
try:
    MAX_CACHE = int(os.environ.get("MITUBE_RITMO_MAX_MB", "256")) * 1024 * 1024
except ValueError:
    log.warning("MITUBE_RITMO_MAX_MB no es un número; se usan 256 MB.")
    MAX_CACHE = 256 * 1024 * 1024

_candado = threading.Lock()
_pendientes: queue.Queue = queue.Queue(MAX_EN_ESPERA)
_en_curso: set[str] = set()
_fallidos: dict[str, float] = {}      # ruta -> momento en que se puede reintentar
_sin_guardar: dict[str, bytes] = {}   # el disco de la caché falló: se entrega de memoria
_hilo: threading.Thread | None = None


def _filtros() -> str:
    n = len(BANDAS)
    partes = [f"[0:a:0]aresample=16000,aformat=sample_fmts=fltp:sample_rates=16000:channel_layouts=mono,"
              f"asplit={n}" + "".join(f"[e{i}]" for i in range(n))]
    for i, (bajo, alto) in enumerate(BANDAS):
        cortes = [f"highpass=f={bajo}:p=2"] * 2 if bajo else []
        cortes += [f"lowpass=f={alto}:p=2"] * 2 if alto else []
        # Elevar al cuadrado y suavizar da la energía; con 25 muestras por segundo basta
        partes.append(f"[e{i}]{','.join(cortes)},asplit[a{i}][b{i}];[a{i}][b{i}]amultiply,"
                      f"lowpass=f=10:p=2,aresample={HZ},"
                      f"aformat=sample_fmts=fltp:sample_rates={HZ}:channel_layouts=mono[s{i}]")
    partes.append("".join(f"[s{i}]" for i in range(n)) + f"amerge=inputs={n}[ritmo]")
    return ";".join(partes)


def normalizar(crudo: bytes) -> bytes:
    """Convierte la energía (float32) en bytes. Cada banda usa su propia escala para
    que los platillos se vean junto al bajo, sin amplificar una banda casi muda."""
    n = len(BANDAS)
    datos = array.array("f")
    datos.frombytes(crudo[:len(crudo) - len(crudo) % (4 * n)])
    if sys.byteorder == "big":
        datos.byteswap()
    if not datos:
        raise RuntimeError("el audio está vacío")
    bandas = [[max(0.0, x) ** 0.5 for x in datos[i::n]] for i in range(n)]
    topes = [sorted(b)[int(len(b) * 0.98)] for b in bandas]
    piso = max(max(topes) * 0.04, 1e-4)
    salida = bytearray(len(datos))
    for i, (banda, tope) in enumerate(zip(bandas, topes)):
        escala = 255 / max(tope, piso)
        salida[i::n] = bytes(min(255, int(x * escala)) for x in banda)
    return bytes((n, HZ)) + salida


def _calcular(ruta: Path) -> bytes:
    reintentar(lambda: ruta.stat())
    return normalizar(reintentar(lambda: _ejecutar(
        ["ffmpeg", "-nostdin", "-v", "error", "-threads", "1", "-filter_complex_threads", "1",
         *_ENTRADA_SEGURA, "-t", str(MAX_SEGUNDOS), "-i", str(ruta), "-filter_complex", _filtros(),
         "-map", "[ritmo]", "-f", "f32le", "-"], timeout=TIEMPO_LIMITE, prioridad=19)))


def _archivo(rel: str) -> Path:
    # Depende de la ruta del audio: si se reemplaza, se vuelve a calcular
    return DIRECTORIO / f"{hashlib.sha256(f'{FORMATO}:{rel}'.encode()).hexdigest()[:32]}.bin"


def _guardar(rel: str, datos: bytes) -> None:
    final = _archivo(rel)
    parcial = final.with_suffix(".parcial")
    try:
        DIRECTORIO.mkdir(exist_ok=True)
        parcial.write_bytes(datos)
        parcial.replace(final)
        recortar(DIRECTORIO, ".bin", MAX_CACHE)
    except OSError:
        log.exception("No se pudo guardar el ritmo en %s", DIRECTORIO)
        with _candado:
            while len(_sin_guardar) >= 20:
                _sin_guardar.pop(next(iter(_sin_guardar)))
            _sin_guardar[rel] = datos


def recortar(directorio: Path, extension: str, tope: int) -> None:
    """Quita los archivos que llevan más tiempo sin usarse hasta volver al tope."""
    archivos = []
    with os.scandir(directorio) as entradas:
        for e in entradas:
            if e.name.endswith(extension):
                s = e.stat()
                archivos.append((s.st_mtime, s.st_size, e.path))
    total = sum(a[1] for a in archivos)
    for _, tamano, ruta in sorted(archivos):
        if total <= tope:
            break
        Path(ruta).unlink(missing_ok=True)
        total -= tamano


def _trabajar() -> None:
    while True:
        rel = _pendientes.get()
        espera = None
        try:
            inicio = time.monotonic()
            _guardar(rel, _calcular(safe_media_path(rel)))
            log.info("Ritmo calculado en %.1f s: %s", time.monotonic() - inicio, rel)
        except (FileNotFoundError, ValueError):
            espera = REINTENTO_DEFINITIVO
            log.warning("Sin ritmo, falta el archivo: %s", rel)
        except OSError:
            espera = REINTENTO_TEMPORAL
            log.exception("Sin ritmo, falló el almacenamiento: %s", rel)
        except Exception:
            espera = REINTENTO_DEFINITIVO
            log.exception("No se pudo calcular el ritmo de %s", rel)
        finally:
            with _candado:
                _en_curso.discard(rel)
                if espera:
                    while len(_fallidos) >= 1000:
                        _fallidos.pop(next(iter(_fallidos)))
                    _fallidos[rel] = time.monotonic() + espera


def obtener(rel: str) -> tuple[bytes | None, bool]:
    """Devuelve (datos, pendiente) sin esperar el cálculo ni tocar los medios."""
    global _hilo
    archivo = _archivo(rel)
    try:
        datos = archivo.read_bytes()
        os.utime(archivo)  # recién usado: será de los últimos en salir de la caché
        return datos, False
    except FileNotFoundError:
        pass
    except OSError:
        log.exception("No se pudo leer %s", archivo)
    with _candado:
        if rel in _sin_guardar:
            return _sin_guardar[rel], False
        if _fallidos.get(rel, 0) > time.monotonic():
            return None, False
        if rel not in _en_curso and not archivo.exists():  # pudo terminar mientras tanto
            if _hilo is None:
                _hilo = threading.Thread(target=_trabajar, name="ritmo", daemon=True)
                _hilo.start()
            try:
                _pendientes.put_nowait(rel)
                _en_curso.add(rel)
            except queue.Full:
                pass  # el navegador vuelve a preguntar
    return None, True
