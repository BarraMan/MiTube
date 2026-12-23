"""Listas de MiTube: compartidas por el portal y visibles para todos los usuarios.
Cualquiera puede reproducirlas y copiarlas a las suyas; solo un administrador las
modifica. Las crea import_listas.py, que respeta lo que un administrador cambie."""
import logging

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from ..database import execute, minusculas, q1, transaccion
from ..listas import (
    COMPARTIDAS, MAX_DESCRIPCION, MAX_NOMBRE, IdRuta, TracksIn, agregar, crear_propia,
    exigir_nombre, ids_de, limpiar, nombre_para_copia, ordenar, quitar, resumen, temas,
)
from ..security import admin_user, current_user

log = logging.getLogger("portal.listas")
router = APIRouter(prefix="/api/shared-playlists", tags=["shared-playlists"])


class SharedIn(BaseModel):
    name: str = Field(min_length=1, max_length=MAX_NOMBRE)
    description: str = Field(default="", max_length=MAX_DESCRIPCION)


def _compartida(playlist_id: int):
    row = q1("SELECT * FROM shared_playlists WHERE id = ? AND deleted = 0", (playlist_id,))
    if row is None:
        raise HTTPException(404, "Lista no encontrada.")
    return row


def _marcar_editada(playlist_id: int, admin_id: int) -> None:
    execute("UPDATE shared_playlists SET edited = 1, updated_at = datetime('now') WHERE id = ?", (playlist_id,))
    log.info("Lista compartida id=%s modificada por admin=%s", playlist_id, admin_id)


@router.get("")
def list_shared(track_id: int | None = Query(None, ge=1, le=2 ** 63 - 1), user=Depends(current_user)):
    return {"playlists": resumen(COMPARTIDAS, "p.id, p.name, p.description, p.updated_at", "p.deleted = 0",
                                 "p.position, p.id", track_id)}


@router.get("/{playlist_id}")
def get_shared(playlist_id: IdRuta, user=Depends(current_user)):
    lista = _compartida(playlist_id)
    contenido = temas(COMPARTIDAS, playlist_id)
    return {"id": lista["id"], "name": lista["name"], "description": lista["description"],
            "updated_at": lista["updated_at"], "track_count": len(contenido),
            "duration": sum(t["duration"] or 0 for t in contenido), "tracks": contenido}


@router.post("/{playlist_id}/copy", status_code=201)
def copy_shared(playlist_id: IdRuta, user=Depends(current_user)):
    """Copia independiente en las listas del usuario."""
    with transaccion():
        lista = _compartida(playlist_id)
        return crear_propia(user["id"], nombre_para_copia(lista["name"], user["id"]),
                            ids_de(COMPARTIDAS, playlist_id))


@router.put("/{playlist_id}")
def edit_shared(playlist_id: IdRuta, data: SharedIn, admin=Depends(admin_user)):
    nombre, descripcion = exigir_nombre(data.name), limpiar(data.description)
    with transaccion():
        _compartida(playlist_id)
        if q1("SELECT 1 FROM shared_playlists WHERE deleted = 0 AND id != ? AND minusculas(name) = ?",
              (playlist_id, minusculas(nombre))):
            raise HTTPException(409, "Ya existe una lista de MiTube con ese nombre.")
        execute("UPDATE shared_playlists SET name = ?, description = ? WHERE id = ?",
                (nombre, descripcion, playlist_id))
        _marcar_editada(playlist_id, admin["id"])
    return {"ok": True, "name": nombre, "description": descripcion}


@router.delete("/{playlist_id}")
def delete_shared(playlist_id: IdRuta, admin=Depends(admin_user)):
    """Conserva la clave para que el importador no la vuelva a crear."""
    with transaccion():
        _compartida(playlist_id)
        execute("DELETE FROM shared_playlist_tracks WHERE playlist_id = ?", (playlist_id,))
        execute("UPDATE shared_playlists SET deleted = 1 WHERE id = ?", (playlist_id,))
        _marcar_editada(playlist_id, admin["id"])
    return {"ok": True}


@router.post("/{playlist_id}/tracks")
def add_shared_tracks(playlist_id: IdRuta, data: TracksIn, admin=Depends(admin_user)):
    with transaccion():
        _compartida(playlist_id)
        resultado = agregar(COMPARTIDAS, playlist_id, data.track_ids)
        if resultado["added"]:
            _marcar_editada(playlist_id, admin["id"])
    if resultado["missing"] == len(set(data.track_ids)):
        raise HTTPException(404, "Tema no encontrado.")
    return resultado


@router.delete("/{playlist_id}/tracks/{track_id}")
def remove_shared_track(playlist_id: IdRuta, track_id: IdRuta, admin=Depends(admin_user)):
    with transaccion():
        _compartida(playlist_id)
        quitar(COMPARTIDAS, playlist_id, track_id)
        _marcar_editada(playlist_id, admin["id"])
    return {"ok": True}


@router.put("/{playlist_id}/order")
def reorder_shared(playlist_id: IdRuta, data: TracksIn, admin=Depends(admin_user)):
    with transaccion():
        _compartida(playlist_id)
        ordenar(COMPARTIDAS, playlist_id, data.track_ids)
        _marcar_editada(playlist_id, admin["id"])
    return {"ok": True}
