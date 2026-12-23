"""Copias de los temas que cualquier televisor puede reproducir: H.264 High 4.1 y AAC LC en
MP4, hasta 720p. Si el original ya cumple se usa tal cual y no se crea nada.

Se hacen a petición. Un único hilo analiza y convierte, con la prioridad más baja, y el tema
que alguien espera frente al televisor pasa antes que los siguientes de la cola y que la
preparación anticipada de la biblioteca (apagada si no se pide). Los originales solo se leen.

Las copias viven en MITUBE_COPIAS, que puede ser un volumen propio. La BD guarda rutas
relativas: la carpeta se puede mover con solo cambiar la configuración."""
import collections
import logging
import os
import re
import shutil
import subprocess
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from .database import BASE_DIR, MEDIA_DIR, execute, q, q1
from .media_processing import (
    _ENTRADA_SEGURA, _ESTALE, borrar_medio, duration_of, ffprobe_info, limitar, reintentar, safe_media_path,
)

log = logging.getLogger("portal.copias")


def _entero(nombre: str, defecto: int) -> int:
    try:
        return max(0, int(os.environ.get(nombre) or defecto))
    except ValueError:
        log.warning("%s no es un número; se usa %s.", nombre, defecto)
        return defecto


DIRECTORIO = Path(os.environ.get("MITUBE_COPIAS") or BASE_DIR / "copias")
MAX_TOTAL = _entero("MITUBE_COPIAS_MAX_MB", 10240) * 1024 ** 2
PRECALENTAR = os.environ.get("MITUBE_COPIAS_PRECALENTAR", "0").strip().lower() in ("1", "si", "sí", "true")

ACTUAL, SIGUIENTE, BIBLIOTECA = 0, 1, 2  # prioridades
MAX_EN_ESPERA = 100
MAX_ARCHIVO = 4 * 1024 ** 3
RESERVA_DISCO = 512 * 1024 ** 2          # espacio que siempre se deja libre
KBPS_VIDEO, KBPS_AUDIO = 1500, 160
EN_USO = "-30 minutes"                   # una copia usada hace menos no se borra para hacer lugar
REINTENTO_ERROR = "-1 day"
PAUSA_FALLO = 60                         # segundos tras una falla del almacenamiento
PAUSA_BIBLIOTECA = 3600

# Propias de este módulo: la limpieza no toca ningún otro archivo
_NOMBRE_RE = re.compile(r"tv-[0-9a-f]{32}\.(mp4|m4a|parcial)")

# El lado corto queda en 720 como mucho y nunca se amplía
_ESCALA = ("scale=w='if(gte(iw,ih),-2,trunc(min(720,iw)/2)*2)'"
           ":h='if(gte(iw,ih),trunc(min(720,ih)/2)*2,-2)',setsar=1,format=yuv420p")


class SinEspacio(Exception):
    pass


class Cancelado(Exception):
    pass


@dataclass
class Trabajo:
    track_id: int
    tipo: str
    prioridad: int
    orden: int
    interesados: set = field(default_factory=set)  # sesiones que lo esperan
    progreso: int = 0
    cancelado: threading.Event = field(default_factory=threading.Event)


_cambio = threading.Condition()
_pendientes: dict[tuple[int, str], Trabajo] = {}
_actual: Trabajo | None = None
_fallidos: dict[tuple[int, str], tuple[float, str]] = {}  # hasta cuándo no se reintenta y por qué
_orden = 0
_hilo: threading.Thread | None = None


# ---------- Consulta ----------

def _original(track_id: int, tipo: str) -> str | None:
    fila = q1("SELECT audio_path, video_path FROM tracks WHERE id = ?", (track_id,))
    return fila[f"{tipo}_path"] if fila else None


def _ruta(rel: str) -> Path:
    if not _NOMBRE_RE.fullmatch(rel):
        raise ValueError("Nombre de copia no válido")
    return DIRECTORIO / rel


def consultar(track_id: int, tipo: str) -> tuple[str, int]:
    """(estado, progreso) sin esperar nada: original, copia, error, sin_espacio, preparando,
    en_espera o pendiente (nadie la ha pedido)."""
    fila = q1("""SELECT c.*, c.status = 'error' AND c.used_at < datetime('now', ?) AS vencido FROM tv_copies c
                 JOIN tracks t ON t.id = c.track_id
                 WHERE c.track_id = ? AND c.kind = ? AND c.source_path =
                       CASE c.kind WHEN 'video' THEN t.video_path ELSE t.audio_path END""",
              (REINTENTO_ERROR, track_id, tipo))
    if fila and not fila["vencido"]:
        if fila["status"] != "copia" or archivo(track_id, tipo):
            return fila["status"], 100
    clave = (track_id, tipo)
    with _cambio:
        if _actual and (_actual.track_id, _actual.tipo) == clave and not _actual.cancelado.is_set():
            return "preparando", _actual.progreso
        if clave in _pendientes:
            return "en_espera", 0
        hasta, motivo = _fallidos.get(clave, (0, ""))
        if hasta > time.monotonic():
            return motivo, 0
    return "pendiente", 0


def archivo(track_id: int, tipo: str) -> Path | None:
    """La copia lista para entregarse, o None si no existe (o alguien borró el archivo)."""
    fila = q1("SELECT path, used_at < datetime('now', '-5 minutes') AS antigua FROM tv_copies "
              "WHERE track_id = ? AND kind = ? AND status = 'copia'", (track_id, tipo))
    if fila is None:
        return None
    try:
        ruta = _ruta(fila["path"])
        if not reintentar(ruta.is_file):
            return None
    except (OSError, ValueError):
        log.exception("No se pudo leer la copia del tema %s", track_id)
        return None
    if fila["antigua"]:  # las que llevan más tiempo sin usarse son las primeras en salir
        execute("UPDATE tv_copies SET used_at = datetime('now') WHERE track_id = ? AND kind = ?", (track_id, tipo))
    return ruta


def archivos_de(track_id: int) -> list[Path]:
    """Copias de un tema que se va a borrar; también detiene la que se esté haciendo."""
    with _cambio:
        for tipo in ("video", "audio"):
            _pendientes.pop((track_id, tipo), None)
        if _actual and _actual.track_id == track_id:
            _actual.cancelado.set()
    return [_ruta(f["path"]) for f in q("SELECT path FROM tv_copies WHERE track_id = ? AND path IS NOT NULL", (track_id,))]


# ---------- Peticiones ----------

def pedir(sesion: int, deseados: list[tuple[int, str]], apremia: bool = True) -> None:
    """Lo que una sesión necesita, en orden; con `apremia`, el primero se está esperando ya.
    Sustituye a su petición anterior: lo que ya no quiere nadie se cancela."""
    global _orden
    with _cambio:
        for clave, t in list(_pendientes.items()):
            if clave not in deseados:
                _soltar(t, sesion)
                if not t.interesados:
                    del _pendientes[clave]
        if _actual and (_actual.track_id, _actual.tipo) not in deseados:
            _soltar(_actual, sesion)
        for i, clave in enumerate(deseados):
            prioridad = ACTUAL if apremia and i == 0 else SIGUIENTE
            if _actual and (_actual.track_id, _actual.tipo) == clave and not _actual.cancelado.is_set():
                _interesar(_actual, sesion, prioridad)
                continue
            t = _pendientes.get(clave)
            if t is None:
                if _fallidos.get(clave, (0, ""))[0] > time.monotonic():
                    continue
                if len(_pendientes) >= MAX_EN_ESPERA:
                    break  # el navegador vuelve a preguntar
                _orden += 1
                t = _pendientes[clave] = Trabajo(*clave, prioridad, _orden)
            _interesar(t, sesion, prioridad)
        # Alguien espera frente al televisor: lo que se adelantaba para después cede el turno
        if _actual and any(t.prioridad == ACTUAL for t in _pendientes.values()) and _actual.prioridad > ACTUAL:
            _actual.cancelado.set()
        if _pendientes:
            _arrancar()
        _cambio.notify()


def _interesar(t: Trabajo, sesion: int, prioridad: int) -> None:
    # Si solo lo quiere esta sesión, también puede bajar: ya se eligió otro tema
    t.prioridad = min(t.prioridad, prioridad) if t.interesados - {sesion} else prioridad
    t.interesados.add(sesion)


def _soltar(t: Trabajo, sesion: int) -> None:
    if sesion in t.interesados:
        t.interesados.discard(sesion)
        if not t.interesados:
            t.cancelado.set()


def _arrancar() -> None:
    global _hilo
    if _hilo is None:
        _hilo = threading.Thread(target=_trabajar, name="copias", daemon=True)
        _hilo.start()


def iniciar() -> None:
    """Al arrancar el portal: solo hay trabajo si se pidió preparar toda la biblioteca."""
    if PRECALENTAR:
        log.info("Se preparan por adelantado las copias de la biblioteca (tope de %s MB)", MAX_TOTAL // 1024 ** 2)
        with _cambio:
            _arrancar()


# ---------- Trabajo ----------

def _trabajar() -> None:
    global _actual
    _limpiar()
    pausa_biblioteca = 0.0
    while True:
        with _cambio:
            _actual = None
            while not _pendientes and not (PRECALENTAR and time.monotonic() >= pausa_biblioteca):
                _cambio.wait(max(1, pausa_biblioteca - time.monotonic()) if PRECALENTAR else None)
            if _pendientes:
                t = min(_pendientes.values(), key=lambda t: (t.prioridad, t.orden))
                del _pendientes[t.track_id, t.tipo]
                _actual = t
        if _actual is None:
            t = _de_la_biblioteca()
            if t is None:
                pausa_biblioteca = time.monotonic() + PAUSA_BIBLIOTECA
                continue
            with _cambio:
                _actual = t
        motivo = _hacer(t)
        if motivo and t.prioridad == BIBLIOTECA:
            pausa_biblioteca = time.monotonic() + (PAUSA_BIBLIOTECA if motivo == "sin_espacio" else PAUSA_FALLO)


def _de_la_biblioteca() -> Trabajo | None:
    """El tema más escuchado que falta por revisar."""
    try:
        filas = q("""SELECT t.id, k.kind FROM tracks t JOIN (SELECT 'video' AS kind UNION SELECT 'audio') k
                     LEFT JOIN tv_copies c ON c.track_id = t.id AND c.kind = k.kind
                     WHERE CASE k.kind WHEN 'video' THEN t.video_path ELSE t.audio_path END IS NOT c.source_path
                     ORDER BY t.play_count DESC, t.id, k.kind DESC LIMIT 50""")
    except Exception:
        log.exception("No se pudo elegir el siguiente tema por preparar")
        return None
    ahora = time.monotonic()
    return next((Trabajo(f["id"], f["kind"], BIBLIOTECA, 0) for f in filas
                 if _fallidos.get((f["id"], f["kind"]), (0, ""))[0] <= ahora), None)


def _hacer(t: Trabajo) -> str | None:
    """Hace un trabajo y devuelve el motivo si no se pudo terminar por ahora."""
    clave, motivo, pausa = (t.track_id, t.tipo), None, PAUSA_FALLO
    try:
        inicio = time.monotonic()
        resultado = _preparar(t)
        if resultado:
            log.info("Tema %s (%s) para televisor: %s en %.1f s", *clave, resultado, time.monotonic() - inicio)
    except Cancelado:
        with _cambio:
            if t.interesados:  # cedió su turno, pero lo siguen esperando
                t.cancelado.clear()
                t.progreso = 0
                _pendientes.setdefault(clave, t)
    except SinEspacio as e:
        motivo = "sin_espacio"
        log.warning("Sin copia para televisor del tema %s: %s", t.track_id, e)
    except OSError:
        motivo = "error"
        log.exception("Sin copia para televisor del tema %s: falló el almacenamiento", t.track_id)
    except Exception:
        motivo, pausa = "error", 3600
        log.exception("No se pudo preparar el tema %s para el televisor", t.track_id)
    if motivo:
        with _cambio:
            while len(_fallidos) >= 1000:
                _fallidos.pop(next(iter(_fallidos)))
            _fallidos[clave] = (time.monotonic() + pausa, motivo)
    return motivo


def _preparar(t: Trabajo) -> str | None:
    rel = _original(t.track_id, t.tipo)
    if not rel or consultar_listo(t.track_id, t.tipo, rel):
        return None
    try:
        ruta = safe_media_path(rel)
        reintentar(lambda: ruta.stat())
        info = ffprobe_info(ruta)
    except (FileNotFoundError, ValueError):
        info = None
    if t.cancelado.is_set():
        raise Cancelado
    formato = _formato(info, t.tipo) if info else None
    if formato is None:
        return _anotar(t, rel, "error")
    if not formato:
        return _anotar(t, rel, "original")
    duracion = duration_of(info)
    estimado = int(duracion * (KBPS_VIDEO * (t.tipo == "video") + KBPS_AUDIO) * 1000 / 8 * 1.05) + 1024 ** 2
    _hacer_lugar(estimado, puede_borrar=t.prioridad != BIBLIOTECA)
    nombre = f"tv-{uuid.uuid4().hex}"
    parcial = DIRECTORIO / f"{nombre}.parcial"
    final = parcial.with_suffix(".mp4" if t.tipo == "video" else ".m4a")
    try:
        _convertir(ruta, formato, parcial, duracion, t)
        with open(parcial, "rb") as f:
            os.fsync(f.fileno())
        tamano = parcial.stat().st_size
        parcial.replace(final)
        return _anotar(t, rel, "copia", final.name, tamano)
    except BaseException as e:
        borrar_medio(parcial)
        borrar_medio(final)
        if isinstance(e, RuntimeError) and not t.cancelado.is_set():
            log.error("ffmpeg no pudo convertir el tema %s: %s", t.track_id, e)
            return _anotar(t, rel, "error")
        raise


def consultar_listo(track_id: int, tipo: str, rel: str) -> bool:
    fila = q1("SELECT status FROM tv_copies WHERE track_id = ? AND kind = ? AND source_path = ? "
              "AND (status != 'error' OR used_at >= datetime('now', ?))", (track_id, tipo, rel, REINTENTO_ERROR))
    return fila is not None and (fila["status"] != "copia" or archivo(track_id, tipo) is not None)


def _anotar(t: Trabajo, rel: str, estado: str, path: str | None = None, tamano: int = 0) -> str:
    anterior = q1("SELECT path FROM tv_copies WHERE track_id = ? AND kind = ?", (t.track_id, t.tipo))
    execute("INSERT OR REPLACE INTO tv_copies (track_id, kind, source_path, status, path, bytes) VALUES (?,?,?,?,?,?)",
            (t.track_id, t.tipo, rel, estado, path, tamano))
    if anterior and anterior["path"]:
        borrar_medio(_ruta(anterior["path"]))
    return estado


# ---------- Qué necesita cada archivo ----------

def _fps(pista: dict) -> float:
    try:
        n, d = (pista.get("avg_frame_rate") or "0/1").split("/")
        return int(n) / int(d)
    except (ValueError, ZeroDivisionError):
        return 0.0


def _imagen_compatible(v: dict) -> bool:
    ancho, alto = int(v.get("width") or 0), int(v.get("height") or 0)
    girado = any(abs(int(d.get("rotation") or 0)) in (90, 270) for d in v.get("side_data_list", []))
    fps = _fps(v)
    return (v.get("codec_name") == "h264"
            and v.get("profile") in ("Constrained Baseline", "Main", "High")
            and v.get("pix_fmt") in ("yuv420p", "yuvj420p")
            and 0 < int(v.get("level") or 0) <= 41
            and v.get("field_order", "progressive") in ("progressive", "unknown")
            and not girado and ancho <= 1920 and alto <= 1080
            and fps <= (61 if ancho * alto <= 1280 * 720 else 31))


def _sonido_compatible(a: dict, solo_audio: bool) -> bool:
    if int(a.get("channels") or 0) > 2:
        return False
    if a.get("codec_name") == "aac":
        return a.get("profile") == "LC"
    if not solo_audio:
        return False
    return a.get("codec_name") == "mp3" or (
        a.get("codec_name") == "flac" and int(a.get("sample_rate") or 0) <= 96000)


def _formato(info: dict, tipo: str) -> list[str] | None:
    """Argumentos para convertir; lista vacía si ya es compatible; None si no se puede."""
    pistas = info.get("streams", [])
    audio = next((s for s in pistas if s.get("codec_type") == "audio"), None)
    video = next((s for s in pistas if s.get("codec_type") == "video"
                  and not s.get("disposition", {}).get("attached_pic")), None)
    if tipo == "audio":
        if audio is None:
            return None
        if _sonido_compatible(audio, True):
            return []
        return ["-map", "0:a:0", *_AAC]
    if video is None:
        return None
    imagen, sonido = _imagen_compatible(video), audio is None or _sonido_compatible(audio, False)
    if imagen and sonido:
        return []
    return ["-map", "0:v:0", "-map", "0:a:0?", *(["-c:v", "copy"] if imagen else _H264),
            *(["-c:a", "copy"] if sonido else _AAC)]


_AAC = ["-c:a", "aac", "-profile:a", "aac_low", "-b:a", f"{KBPS_AUDIO}k", "-ac", "2", "-ar", "48000",
        "-af", "aresample=async=1:first_pts=0"]
_H264 = ["-vf", _ESCALA, "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-profile:v", "high",
         "-level:v", "4.1", "-maxrate", f"{KBPS_VIDEO}k", "-bufsize", f"{2 * KBPS_VIDEO}k", "-g", "120",
         "-fpsmax", "60"]


def _convertir(ruta: Path, formato: list[str], salida: Path, duracion: float, t: Trabajo) -> None:
    args = ["ffmpeg", "-y", "-nostdin", "-v", "error", "-nostats", "-progress", "pipe:1", "-threads", "2",
            *_ENTRADA_SEGURA, "-i", str(ruta), *formato, "-threads", "2", "-map_metadata", "-1", "-sn", "-dn",
            "-movflags", "+faststart", "-f", "mp4", str(salida)]
    errores: collections.deque = collections.deque(maxlen=8)
    limite = time.monotonic() + max(900, duracion * 10)
    with subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          text=True, errors="replace") as proc:
        fin = threading.Event()

        def vigilar():
            while not fin.wait(0.2):
                if t.cancelado.is_set() or time.monotonic() > limite:
                    proc.kill()
                    return

        vigia = threading.Thread(target=vigilar, daemon=True)
        vigia.start()
        try:
            limitar(proc, 19, MAX_ARCHIVO)
            for linea in proc.stdout:
                if m := re.fullmatch(r"out_time_us=(\d+)\s*", linea):
                    if duracion:
                        t.progreso = min(99, int(int(m[1]) / 1e4 / duracion))
                elif not re.match(r"\w+=", linea):
                    errores.append(linea.strip())
            proc.wait()
        except BaseException:
            proc.kill()
            raise
        finally:
            fin.set()
            vigia.join()
    if t.cancelado.is_set():
        raise Cancelado
    texto = " ".join(errores)[-500:]
    if proc.returncode:
        if "stale file handle" in texto.lower():
            raise OSError(_ESTALE, "Archivo obsoleto en el almacenamiento")
        if "no space left" in texto.lower():
            raise SinEspacio("el disco se llenó")
        raise RuntimeError(f"código {proc.returncode}: {texto}")


# ---------- Espacio ----------

def _exigir_carpeta() -> None:
    copias, medios = DIRECTORIO.resolve(), MEDIA_DIR.resolve()
    if copias.is_relative_to(medios) or medios.is_relative_to(copias):
        raise SinEspacio("MITUBE_COPIAS no puede estar dentro de la carpeta de medios ni contenerla")
    try:
        DIRECTORIO.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        raise SinEspacio(f"no se puede usar {DIRECTORIO} ({e.strerror})") from e
    if not os.access(DIRECTORIO, os.W_OK):
        raise SinEspacio(f"no se puede escribir en {DIRECTORIO}")


def _hacer_lugar(necesario: int, puede_borrar: bool) -> None:
    """Respeta el tope y el espacio libre quitando las copias que llevan más tiempo sin usarse."""
    _exigir_carpeta()
    ocupado = q1("SELECT COALESCE(SUM(bytes), 0) AS n FROM tv_copies")["n"]
    sobran = max(ocupado + necesario - MAX_TOTAL,
                 necesario + RESERVA_DISCO - shutil.disk_usage(DIRECTORIO).free)
    if sobran <= 0:
        return
    viejas = q("SELECT track_id, kind, path, bytes FROM tv_copies WHERE status = 'copia' "
               "AND used_at < datetime('now', ?) ORDER BY used_at", (EN_USO,)) if puede_borrar else []
    if sum(v["bytes"] for v in viejas) < sobran:
        raise SinEspacio("no cabe dentro del tope ni del espacio libre")
    for v in viejas:
        if sobran <= 0:
            break
        execute("DELETE FROM tv_copies WHERE track_id = ? AND kind = ?", (v["track_id"], v["kind"]))
        borrar_medio(_ruta(v["path"]))
        sobran -= v["bytes"]


def _limpiar() -> None:
    """Quita lo que dejó a medias un apagón y las copias de temas que ya no existen."""
    try:
        _exigir_carpeta()
        conocidas = {f["path"] for f in q("SELECT path FROM tv_copies WHERE path IS NOT NULL")}
        with os.scandir(DIRECTORIO) as entradas:
            sobrantes = [e.path for e in entradas if _NOMBRE_RE.fullmatch(e.name) and e.name not in conocidas]
        for ruta in sobrantes:
            borrar_medio(Path(ruta))
    except SinEspacio as e:
        log.warning("Copias para televisor desactivadas: %s", e)
    except Exception:
        log.exception("No se pudo revisar la carpeta de copias")
