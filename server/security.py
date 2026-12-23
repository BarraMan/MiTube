"""Seguridad: hasheo argon2id, sesiones server-side, políticas de contraseña y bloqueo."""
import hashlib
import logging
import re
import secrets
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import Depends, HTTPException, Request, Response

from .database import execute, q1
from .limites import FrenoAcceso
from .red import es_https

log = logging.getLogger("portal.security")

ph = PasswordHasher()  # argon2id por defecto

SESSION_HOURS = 24        # inactividad
SESSION_MAX_DAYS = 30     # vida total, aunque se use a diario
COOKIE = "mitube_sesion"
METODOS_SEGUROS = {"GET", "HEAD", "OPTIONS"}

freno = FrenoAcceso()

# Cada hash argon2id usa ~64 MB: sin tope, varios logins a la vez agotan la memoria
_argon2 = threading.BoundedSemaphore(3)

USERNAME_RE = re.compile(r"[a-zA-Z0-9_]{3,32}")
EMAIL_RE = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]{2,}")


@contextmanager
def _turno_argon2():
    if not _argon2.acquire(timeout=10):
        raise HTTPException(429, "El servidor está ocupado. Intenta de nuevo en unos segundos.")
    try:
        yield
    finally:
        _argon2.release()


def hash_password(password: str) -> str:
    with _turno_argon2():
        return ph.hash(password)


# Hash de relleno: una cuenta inexistente tarda lo mismo que una real
_HASH_RELLENO = ph.hash(secrets.token_urlsafe(16))


def verify_password(password_hash: str | None, password: str) -> bool:
    """Con password_hash=None hace el mismo trabajo y devuelve False."""
    try:
        with _turno_argon2():
            return ph.verify(password_hash or _HASH_RELLENO, password) and password_hash is not None
    except HTTPException:
        raise
    except VerifyMismatchError:
        return False
    except Exception:
        log.exception("Error verificando hash de contraseña")
        return False


def validate_password_strength(password: str) -> str | None:
    """Devuelve un mensaje de error o None si la contraseña es válida."""
    if len(password) < 10:
        return "La contraseña debe tener al menos 10 caracteres."
    if len(password) > 128:
        return "La contraseña es demasiado larga (máx. 128)."
    if not re.search(r"[a-z]", password):
        return "Debe incluir al menos una minúscula."
    if not re.search(r"[A-Z]", password):
        return "Debe incluir al menos una mayúscula."
    if not re.search(r"[0-9]", password):
        return "Debe incluir al menos un dígito."
    if not re.search(r"[^a-zA-Z0-9]", password):
        return "Debe incluir al menos un símbolo."
    return None


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def create_session(user_id: int, user_agent: str, ip: str) -> str:
    token = secrets.token_urlsafe(32)  # 256 bits
    execute(
        "INSERT INTO sessions (token_hash, user_id, expires_at, user_agent, ip) VALUES (?,?,?,?,?)",
        (_token_hash(token), user_id, _iso(_now() + timedelta(hours=SESSION_HOURS)), user_agent[:256], ip[:64]),
    )
    return token


def destroy_session(token: str) -> None:
    execute("DELETE FROM sessions WHERE token_hash = ?", (_token_hash(token),))


def destroy_user_sessions(user_id: int, excepto: int = 0) -> None:
    """Cierra las sesiones del usuario; `excepto` conserva la sesión en uso."""
    execute("DELETE FROM sessions WHERE user_id = ? AND id != ?", (user_id, excepto))


def purge_expired_sessions() -> None:
    execute("DELETE FROM sessions WHERE expires_at < ? OR created_at < ?",
            (_iso(_now()), _iso(_now() - timedelta(days=SESSION_MAX_DAYS))))


def get_session_user(token: str):
    """Valida token y devuelve fila de usuario, renovando la sesión (sliding)."""
    if not token or len(token) > 128:
        return None
    row = q1(
        """SELECT s.id AS session_id, s.expires_at, s.created_at AS session_created, u.* FROM sessions s
           JOIN users u ON u.id = s.user_id
           WHERE s.token_hash = ? AND u.is_active = 1""",
        (_token_hash(token),),
    )
    if row is None:
        return None
    if (row["expires_at"] < _iso(_now())
            or row["session_created"] < _iso(_now() - timedelta(days=SESSION_MAX_DAYS))):
        execute("DELETE FROM sessions WHERE id = ?", (row["session_id"],))
        return None
    # Renovación deslizante; como mucho cada 10 min para no escribir en cada petición
    nueva = _now() + timedelta(hours=SESSION_HOURS)
    if row["expires_at"] < _iso(nueva - timedelta(minutes=10)):
        execute("UPDATE sessions SET expires_at = ? WHERE id = ?", (_iso(nueva), row["session_id"]))
    return row


def poner_cookie(response: Response, request: Request, token: str) -> None:
    """Cookie de sesión inaccesible para JavaScript. `Secure` solo si el navegador
    llegó por HTTPS, para que siga funcionando el acceso por HTTP en la red local."""
    response.set_cookie(COOKIE, token, max_age=SESSION_MAX_DAYS * 86400, path="/",
                        httponly=True, samesite="lax", secure=es_https(request))


def quitar_cookie(response: Response) -> None:
    response.delete_cookie(COOKIE, path="/", httponly=True, samesite="lax")


def token_de(request: Request) -> tuple[str | None, bool]:
    """Devuelve (token, vino_en_cookie). Bearer (scripts) tiene prioridad sobre la cookie."""
    auth = request.headers.get("authorization", "")
    if auth.startswith("Bearer "):
        return auth[7:].strip(), False
    return request.cookies.get(COOKIE), True


def current_user(request: Request):
    token, por_cookie = token_de(request)
    # Anti-CSRF: otro sitio no puede añadir esta cabecera sin permiso CORS (que no se da)
    if (token and por_cookie and request.method not in METODOS_SEGUROS
            and request.headers.get("x-requested-with") != "MiTube"):
        raise HTTPException(status_code=403, detail="Solicitud rechazada: falta la cabecera de la aplicación.")
    user = get_session_user(token) if token else None
    if user is None:
        raise HTTPException(status_code=401, detail="Sesión inválida o expirada.")
    return user


def admin_user(user=Depends(current_user)):
    if user["role"] != "admin":
        log.warning("Acceso admin denegado a user_id=%s", user["id"])
        raise HTTPException(status_code=403, detail="Se requiere rol de administrador.")
    return user


def register_failed_login(user_id: int) -> None:
    """Contador informativo del panel; el freno real está en `freno`."""
    execute("UPDATE users SET failed_login_attempts = failed_login_attempts + 1 WHERE id = ?", (user_id,))


def reset_failed_logins(user_id: int) -> None:
    execute("UPDATE users SET failed_login_attempts = 0, locked_until = NULL "
            "WHERE id = ? AND (failed_login_attempts != 0 OR locked_until IS NOT NULL)", (user_id,))
