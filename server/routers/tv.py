"""Transmisión al televisor: enlaces firmados y preparación de copias compatibles."""
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from .. import copias, enlaces
from ..database import q1
from ..security import current_user
from .stream import MIME, _resolve_track_file, ruta_portada, servir

router = APIRouter(prefix="/api/tv", tags=["tv"])

ADELANTO = 5  # temas siguientes que se preparan mientras suena el actual


class Peticion(BaseModel):
    # En orden: el primero es el que se quiere ver ya. Vacía: se dejó de transmitir
    track_ids: list[int] = Field(max_length=30)
    modo: str = Field(default="video", pattern="^(video|audio)$")


@router.post("/enlaces")
def pedir_enlaces(p: Peticion, user=Depends(current_user)):
    """Enlaces de los temas listos y avance de los que faltan. No espera las conversiones:
    se vuelve a preguntar. Lo que se pidió antes y ya no viene en la lista se cancela."""
    sesion, temas, faltan = user["session_id"], [], []
    for tid in dict.fromkeys(p.track_ids):
        t = q1("SELECT * FROM tracks WHERE id = ?", (tid,))
        if t is None:
            continue
        tipo = "video" if p.modo == "video" and t["video_path"] else "audio"
        estado, progreso = copias.consultar(tid, tipo)
        if estado in ("error", "sin_espacio") and tipo == "video":
            tipo, motivo = "audio", estado  # mejor escucharlo que no transmitir nada
            estado, progreso = copias.consultar(tid, tipo)
        else:
            motivo = None
        temas.append((t, tipo, estado, progreso, motivo))
        if estado in ("pendiente", "en_espera", "preparando") and len(faltan) <= ADELANTO:
            faltan.append((tid, tipo))
    # Si el primero ya está listo, los demás no tienen prisa
    apremia = bool(temas) and bool(faltan) and faltan[0][0] == temas[0][0]["id"]
    copias.pedir(sesion, faltan, apremia)
    return {"temas": [_tema(sesion, *datos) for datos in temas]}


def _tema(sesion: int, t, tipo: str, estado: str, progreso: int, motivo: str | None) -> dict:
    r = {"id": t["id"], "tipo": tipo, "estado": "en_espera" if estado == "pendiente" else estado,
         "progreso": progreso, "motivo": motivo}
    if estado in ("original", "copia"):
        ext = ("." + t[f"{tipo}_path"].rsplit(".", 1)[-1].lower() if estado == "original"
               else ".mp4" if tipo == "video" else ".m4a")
        r["estado"] = "listo"
        r["url"] = enlaces.crear(sesion, t["id"], tipo if estado == "original" else f"copia-{tipo}",
                                 t["duration_seconds"], ext)
        r["mime"] = MIME.get(ext, "application/octet-stream")
        r["caratula"] = enlaces.crear(sesion, t["id"], "caratula", t["duration_seconds"],
                                      "." + t["cover_path"].rsplit(".", 1)[-1].lower()) if t["cover_path"] else None
    return r


@router.api_route("/{firma}/{nombre}", methods=["GET", "HEAD"])
def abrir_enlace(firma: str, nombre: str, request: Request):
    """Lo que pide el televisor. Sin cookie: el enlace es el permiso."""
    permiso = enlaces.abrir(firma)
    if permiso is None:
        raise HTTPException(403, "El enlace no es válido o ya venció.")
    sesion, tid, variante = permiso
    if variante == "caratula":
        ruta = ruta_portada(tid)
    elif variante.startswith("copia-"):
        ruta = copias.archivo(tid, variante[6:])
        if ruta is None:
            raise HTTPException(404, "La copia ya no está disponible.")
    else:
        ruta, _ = _resolve_track_file(tid, variante)
    # El receptor de Google es una página de otro origen. Sin credenciales no hay nada que
    # proteger con CORS: quien tiene el enlace ya puede leer ese archivo, y solo ese
    return servir(ruta, request, {
        "Cache-Control": "private, max-age=3600",
        "Access-Control-Allow-Origin": "*",
        "Access-Control-Expose-Headers": "Content-Length, Content-Range, Accept-Ranges",
        "Cross-Origin-Resource-Policy": "cross-origin",
        "Referrer-Policy": "no-referrer",
    }, vigente=lambda: enlaces.sesion_abierta(sesion))
