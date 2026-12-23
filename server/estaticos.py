"""Interfaz web: HTML, estáticos con versión en la URL y archivos de la app instalable.

La versión es un resumen del contenido de static/. Forma parte de la ruta
(/v/<versión>/js/app.js), así que los módulos que se importan entre sí la heredan y
un CDN o el navegador pueden guardarlos para siempre: una versión nueva usa otras URL.
El HTML, sw.js y el manifiesto se revalidan siempre."""
import hashlib
import json
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import Response
from fastapi.staticfiles import StaticFiles

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"
SIN_CACHE = {"Cache-Control": "no-cache", "CDN-Cache-Control": "no-store"}
INMUTABLE = "public, max-age=31536000, immutable"


def _archivos(*carpetas: str) -> list[str]:
    return sorted(p.relative_to(STATIC_DIR).as_posix() for c in carpetas
                  for p in (STATIC_DIR / c).rglob("*") if p.is_file())


def _resumen(rutas: list[str]) -> str:
    h = hashlib.sha256()
    for ruta in rutas:
        h.update(ruta.encode() + b"\0" + (STATIC_DIR / ruta).read_bytes() + b"\0")
    return h.hexdigest()[:12]


VERSION = _resumen(_archivos("."))
# Los iconos llevan su propia versión: el sistema no vuelve a pedirlos en cada actualización
_ICONOS = {i: f"/{i}?v={_resumen([i])}" for i in _archivos("icons")}


def _preparar(nombre: str) -> str:
    texto = (STATIC_DIR / nombre).read_text(encoding="utf-8")
    for ruta, url in _ICONOS.items():
        texto = texto.replace(f'"{ruta}"', f'"{url}"')
    return texto


_HTML = _preparar("index.html").replace('"css/', f'"/v/{VERSION}/css/').replace('"js/', f'"/v/{VERSION}/js/')
_MANIFIESTO = _preparar("manifest.webmanifest")
_INTERFAZ = ["/", *(f"/v/{VERSION}/{a}" for a in _archivos("css", "js")), *_ICONOS.values()]
_SW = (STATIC_DIR / "sw.js").read_text(encoding="utf-8") \
    .replace("'__VERSION__'", json.dumps(VERSION)).replace("['__INTERFAZ__']", json.dumps(_INTERFAZ))

router = APIRouter()


@router.get("/")
def index():
    return Response(_HTML, media_type="text/html", headers=SIN_CACHE)


@router.get("/sw.js")
def service_worker():
    return Response(_SW, media_type="text/javascript", headers=SIN_CACHE)


@router.get("/manifest.webmanifest")
def manifiesto():
    return Response(_MANIFIESTO, media_type="application/manifest+json", headers=SIN_CACHE)


class Versionados(StaticFiles):
    """Solo la versión actual existe. Otra respondería con archivos que no
    corresponden y el CDN los guardaría con la URL equivocada."""

    async def get_response(self, path: str, scope):
        version, _, resto = path.replace("\\", "/").partition("/")
        if version != VERSION:
            raise HTTPException(404, "Esta versión ya no está disponible.", headers={"Cache-Control": "no-store"})
        r = await super().get_response(resto, scope)
        r.headers["Cache-Control"] = INMUTABLE
        return r
