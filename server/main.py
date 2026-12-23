"""Portal Multimedia — aplicación FastAPI principal.
Incluye cabeceras de seguridad, rate limiting básico, manejo global de errores
(el detalle técnico va al log, nunca a la respuesta) y servido estático local."""
import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException

from . import copias, estaticos
from .database import init_db
from .enlaces import SinEnlaces, ocultar
from .limites import LimitePeticiones
from .media_processing import MAX_COVER_BYTES, MAX_UPLOAD_BYTES, ensure_dirs
from .red import clave_ip, ip_cliente, registrar_configuracion
from .routers import admin, auth, playlists, shared_playlists, stream, tracks, tv

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
log = logging.getLogger("portal")
logging.getLogger("uvicorn.access").addFilter(SinEnlaces())

init_db()
ensure_dirs()
registrar_configuracion()
copias.iniciar()

app = FastAPI(title="MiTube", docs_url=None, redoc_url=None, openapi_url=None)

# Sin CORS: el portal y su API comparten origen. Los scripts usan Bearer y no lo necesitan.

# Lo único de terceros: el SDK de Google Cast, que se descarga al tocar el botón de transmitir
# (static/js/cast.js). Se limita a sus tres carpetas porque el nombre incluye la versión.
CAST = " ".join(f"https://www.gstatic.com/{r}/" for r in ("cv/js/sender/v1", "cast/sdk/libs/sender", "eureka/clank"))

# ---- Límites en memoria (por IP y ruta sensible) ----
_peticiones = LimitePeticiones()
_LIMITS = {"/api/auth/login": (10, 60), "/api/auth/register": (10, 60),
           "/api/auth/change-password": (10, 60), "/api/download": (60, 60)}
MAX_CUERPO = 256 * 1024
MAX_CUERPO_SUBIDA = MAX_UPLOAD_BYTES + MAX_COVER_BYTES + 1024 * 1024


class LimiteCuerpo:
    """Rechaza cuerpos demasiado grandes por Content-Length y, si no viene
    (envío por partes), contando los bytes que llegan de verdad."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        limite = MAX_CUERPO_SUBIDA if scope["path"] == "/api/admin/tracks" else MAX_CUERPO
        demasiado = HTTPException(413, "La solicitud es demasiado grande.")
        largo = dict(scope["headers"]).get(b"content-length", b"0")
        if not largo.isdigit() or int(largo) > limite:
            r = JSONResponse({"detail": demasiado.detail}, status_code=413, headers={"Connection": "close"})
            return await r(scope, receive, send)
        recibido = 0

        async def contado():
            nonlocal recibido
            mensaje = await receive()
            recibido += len(mensaje.get("body", b""))
            if recibido > limite:
                raise demasiado
            return mensaje

        return await self.app(scope, contado, send)


app.add_middleware(LimiteCuerpo)


@app.exception_handler(RequestValidationError)
async def datos_invalidos(request: Request, exc: RequestValidationError):
    """Como la respuesta estándar, pero sin repetir los datos enviados (contraseñas)."""
    return JSONResponse({"detail": [{k: e[k] for k in ("type", "loc", "msg")} for e in exc.errors()]},
                        status_code=422)


@app.middleware("http")
async def security_middleware(request: Request, call_next):
    path = request.url.path
    ip = ip_cliente(request)
    for prefix, (limit, window) in _LIMITS.items():
        if path.startswith(prefix):
            if _peticiones.excede(f"{clave_ip(ip)}:{prefix}", limit, window):
                log.warning("Rate limit alcanzado ip=%s ruta=%s", ip, prefix)
                return JSONResponse({"detail": "Demasiadas solicitudes. Espera un momento."}, status_code=429)
    try:
        response = await call_next(request)
    except Exception:
        log.exception("Error no controlado en %s", ocultar(path))
        # 4xx: el proxy de despliegue reescribe los 5xx; el detalle queda solo en el log
        return JSONResponse({"detail": "Error interno del servidor."}, status_code=422)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    # Anti-mojibake: FastAPI/Starlette sirve application/json SIN charset ->
    # el cliente/proxy puede decodificar como Latin-1 y el acento (é) se ve
    # como 'Ã©'. Añadimos charset=utf-8 a JSON y text/* (no a octet-stream/image).
    _ct = response.headers.get("content-type")
    if _ct and "charset" not in _ct.lower():
        _low = _ct.lower()
        if "json" in _low or (_low.startswith("text/") and "event-stream" not in _low):
            response.headers["content-type"] = _ct + "; charset=utf-8"
    if path.startswith("/api/"):
        response.headers.setdefault("Cache-Control", "no-store")
    else:
        # Revalidar siempre: así una actualización no mezcla versiones de HTML y JS
        response.headers.setdefault("Cache-Control", "no-cache")
        response.headers.setdefault(
            "Content-Security-Policy",
            f"default-src 'none'; script-src 'self' {CAST}; connect-src 'self'; media-src 'self'; "
            "img-src 'self' data:; style-src 'self' https://api.fontshare.com; "
            "font-src 'self' https://cdn.fontshare.com; "
            "manifest-src 'self'; worker-src 'self'; "
            "base-uri 'none'; form-action 'self'; frame-ancestors 'self'",
        )
    return response


app.include_router(auth.router)
app.include_router(tracks.router)
app.include_router(playlists.router)
app.include_router(shared_playlists.router)
app.include_router(stream.router)
app.include_router(tv.router)
app.include_router(admin.router)


@app.get("/api/health")
def health():
    return {"ok": True}


# ---- Interfaz web ----
app.include_router(estaticos.router)
app.mount("/v", estaticos.Versionados(directory=estaticos.STATIC_DIR), name="versionados")
app.mount("/icons", StaticFiles(directory=estaticos.STATIC_DIR / "icons"), name="icons")
# Rutas de versiones anteriores
app.mount("/css", StaticFiles(directory=estaticos.STATIC_DIR / "css"), name="css")
app.mount("/js", StaticFiles(directory=estaticos.STATIC_DIR / "js"), name="js")
app.mount("/static", StaticFiles(directory=estaticos.STATIC_DIR), name="static")
