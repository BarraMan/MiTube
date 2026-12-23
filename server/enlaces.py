"""Enlaces firmados para el televisor, que no tiene la cookie de sesión.

Cada enlace abre un solo archivo de un solo tema, caduca y depende de la sesión que lo
pidió: al cerrarla, o al desactivar al usuario, deja de valer. Ninguna otra ruta lo acepta."""
import base64
import hashlib
import hmac
import logging
import re
import time
from datetime import timedelta

from .database import get_setting, q1
from .security import SESSION_MAX_DAYS, _iso, _now

VIGENCIA = 6 * 3600  # segundos, además de la duración del tema: alcanza para una pausa larga
VARIANTES = {"video", "audio", "copia-video", "copia-audio", "caratula"}
RUTA = "/api/tv/"

_FIRMA_RE = re.compile(r"[A-Za-z0-9_-]{1,120}\.[A-Za-z0-9_-]{43}")
# Para el registro: lo que venga en la ruta de los enlaces, aunque esté incompleto, y todo lo que
# tenga forma de enlace, aunque llegue a otra ruta o como parámetro: ahí también serviría a quien lo lea
_OCULTAR_RE = re.compile(
    rf"(?P<ruta>{re.escape(RUTA)})(?!enlaces(?:[\s/?]|$))[^\s/?]+"
    r"|(?<![A-Za-z0-9_-])[A-Za-z0-9_-]+(?:\.|%2[Ee])[A-Za-z0-9_-]{43}(?![A-Za-z0-9_-])")


def _firmar(datos: bytes) -> str:
    clave = bytes.fromhex(get_setting("clave_enlaces"))
    return _b64(hmac.new(clave, b"mitube-tv:" + datos, hashlib.sha256).digest())


def _b64(datos: bytes) -> str:
    return base64.urlsafe_b64encode(datos).rstrip(b"=").decode()


def crear(sesion: int, track_id: int, variante: str, duracion: float, extension: str) -> str:
    """Dirección (sin dominio) para que el televisor pida ese archivo."""
    vence = int(time.time() + VIGENCIA + max(0, duracion or 0))
    datos = _b64(f"{sesion}:{track_id}:{variante}:{vence}".encode())
    return f"{RUTA}{datos}.{_firmar(datos.encode())}/tema{extension}"


def abrir(firma: str) -> tuple[int, int, str] | None:
    """Devuelve (sesión, tema, variante) si el enlace es auténtico y sigue vigente."""
    if not _FIRMA_RE.fullmatch(firma):
        return None
    datos, _, mac = firma.partition(".")
    if not hmac.compare_digest(mac, _firmar(datos.encode())):
        return None
    sesion, track_id, variante, vence = base64.urlsafe_b64decode(datos + "=" * (-len(datos) % 4)).decode().split(":")
    if int(vence) < time.time() or variante not in VARIANTES or not sesion_abierta(int(sesion)):
        return None
    return int(sesion), int(track_id), variante


def sesion_abierta(sesion: int) -> bool:
    return q1("SELECT 1 FROM sessions s JOIN users u ON u.id = s.user_id "
              "WHERE s.id = ? AND u.is_active = 1 AND s.expires_at >= ? AND s.created_at >= ?",
              (sesion, _iso(_now()), _iso(_now() - timedelta(days=SESSION_MAX_DAYS)))) is not None


def ocultar(texto: str) -> str:
    return _OCULTAR_RE.sub(lambda m: (m["ruta"] or "") + "[enlace]", texto)


class SinEnlaces(logging.Filter):
    """El registro de accesos anota la dirección completa: el enlace no debe quedar ahí."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.args, tuple):
            record.args = tuple(ocultar(a) if isinstance(a, str) else a for a in record.args)
        return True
