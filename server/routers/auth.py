"""Rutas de autenticación: registro, login con espera progresiva, logout, perfil."""
import logging
import sqlite3

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from ..database import execute, get_setting, q1
from ..red import clave_ip, ip_cliente
from ..security import (
    EMAIL_RE, USERNAME_RE, create_session, current_user, destroy_session,
    destroy_user_sessions, freno, hash_password, poner_cookie, purge_expired_sessions,
    quitar_cookie, register_failed_login, reset_failed_logins, token_de,
    validate_password_strength, verify_password,
)

log = logging.getLogger("portal.auth")
router = APIRouter(prefix="/api/auth", tags=["auth"])

GENERIC_LOGIN_ERROR = "Credenciales inválidas."


class RegisterIn(BaseModel):
    username: str = Field(min_length=3, max_length=32)
    email: str = Field(min_length=5, max_length=254)
    password: str = Field(min_length=1, max_length=256)


class LoginIn(BaseModel):
    username: str = Field(min_length=1, max_length=254)
    password: str = Field(min_length=1, max_length=256)


def _public_user(u) -> dict:
    return {"id": u["id"], "username": u["username"], "email": u["email"], "role": u["role"]}


@router.get("/config")
def public_config():
    """Configuración pública mínima para la pantalla de acceso (sin datos sensibles)."""
    return {"public_registration": get_setting("public_registration", "0") == "1"}


@router.post("/register", status_code=201)
def register(data: RegisterIn, request: Request, response: Response):
    if get_setting("public_registration", "0") != "1":
        log.warning("Intento de registro con el registro público deshabilitado")
        raise HTTPException(403, "El registro público está deshabilitado. Contacta al administrador.")
    # Validación redundante en backend (el frontend ya validó)
    if not USERNAME_RE.fullmatch(data.username):
        raise HTTPException(400, "Usuario inválido: 3-32 caracteres alfanuméricos o _.")
    if not EMAIL_RE.fullmatch(data.email):
        raise HTTPException(400, "Correo electrónico inválido.")
    err = validate_password_strength(data.password)
    if err:
        raise HTTPException(400, err)
    if q1("SELECT id FROM users WHERE username = ? OR email = ?", (data.username, data.email)):
        raise HTTPException(409, "El usuario o correo ya está registrado.")
    try:
        uid = execute(
            "INSERT INTO users (username, email, password_hash) VALUES (?,?,?)",
            (data.username, data.email, hash_password(data.password)),
        )
    except sqlite3.IntegrityError:  # dos registros simultáneos
        raise HTTPException(409, "El usuario o correo ya está registrado.")
    log.info("Usuario registrado id=%s", uid)
    token = create_session(uid, request.headers.get("user-agent", ""), ip_cliente(request))
    poner_cookie(response, request, token)
    user = q1("SELECT * FROM users WHERE id = ?", (uid,))
    return {"token": token, "user": _public_user(user)}


def _frenar_login(cuenta: str, ip: str, user) -> None:
    """Mismas respuestas exista o no la cuenta: no revelan nada."""
    espera = freno.espera(cuenta, clave_ip(ip))
    if espera:
        minutos = (espera + 59) // 60
        raise HTTPException(
            423, f"Demasiados intentos fallidos. Intenta de nuevo en {minutos} "
                 f"{'minuto' if minutos == 1 else 'minutos'}.", headers={"Retry-After": str(espera)})
    if freno.cuenta_saturada(cuenta) and not (
            user and q1("SELECT 1 FROM sessions WHERE user_id = ? AND ip = ?", (user["id"], ip))):
        raise HTTPException(429, "Hay demasiados intentos fallidos con esta cuenta. "
                                 "Intenta de nuevo en unos minutos.", headers={"Retry-After": "300"})


@router.post("/login")
def login(data: LoginIn, request: Request, response: Response):
    purge_expired_sessions()
    ip = ip_cliente(request)
    user = q1("SELECT * FROM users WHERE username = ? OR email = ?", (data.username, data.username))
    cuenta = f"id:{user['id']}" if user else f"nombre:{data.username.casefold()}"
    _frenar_login(cuenta, ip, user)
    # Se verifica siempre, aunque la cuenta no exista: el tiempo tampoco la delata
    valida = verify_password(user["password_hash"] if user else None, data.password)
    if not valida or not user["is_active"]:
        freno.fallo(cuenta, clave_ip(ip))
        if user:
            register_failed_login(user["id"])
        log.warning("Login fallido ip=%s user_id=%s", ip, user["id"] if user else "-")
        raise HTTPException(401, GENERIC_LOGIN_ERROR)
    freno.exito(cuenta, clave_ip(ip))
    reset_failed_logins(user["id"])
    # Token nuevo en cada login (anti session-fixation)
    token = create_session(user["id"], request.headers.get("user-agent", ""), ip)
    poner_cookie(response, request, token)
    log.info("Login correcto user_id=%s", user["id"])
    return {"token": token, "user": _public_user(user)}


@router.post("/logout")
def logout(request: Request, response: Response, user=Depends(current_user)):
    destroy_session(token_de(request)[0])
    quitar_cookie(response)
    # Portadas y audio que el navegador guardó con esta sesión
    response.headers["Clear-Site-Data"] = '"cache"'
    return {"ok": True}


@router.get("/me")
def me(user=Depends(current_user)):
    return _public_user(user)


class ChangePasswordIn(BaseModel):
    current: str = Field(min_length=1, max_length=256)
    new: str = Field(min_length=10, max_length=128)


@router.post("/change-password")
def change_password(data: ChangePasswordIn, request: Request, user=Depends(current_user)):
    """Cambia la propia contraseña. Verifica la actual y re-valida la nueva."""
    if not verify_password(user["password_hash"], data.current):
        raise HTTPException(401, "La contraseña actual no es correcta.")
    err = validate_password_strength(data.new)
    if err:
        raise HTTPException(400, err)
    if data.current == data.new:
        raise HTTPException(400, "La nueva contraseña debe ser distinta de la actual.")
    execute("UPDATE users SET password_hash = ? WHERE id = ?",
          (hash_password(data.new), user["id"]))
    reset_failed_logins(user["id"])
    # Quien tuviera la contraseña anterior queda fuera; se conserva esta sesión
    destroy_user_sessions(user["id"], excepto=user["session_id"])
    log.info("Contraseña cambiada por el usuario id=%s", user["id"])
    return {"ok": True}
