"""Listas de reproducción: privadas de cada usuario.
Toda consulta filtra por dueño; la lista de otra persona responde 404, igual
que una inexistente, para no revelar que existe."""
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from ..database import execute, minusculas, q1, transaccion
from ..listas import (
    MAX_LISTAS, MAX_NOMBRE, MAX_TEMAS, PROPIAS, IdRuta, Ids, TracksIn, agregar, crear_propia,
    exigir_nombre, ids_de, nombre_para_copia, ordenar, quitar, resumen, temas,
)
from ..security import current_user

router = APIRouter(prefix="/api/playlists", tags=["playlists"])


class PlaylistIn(BaseModel):
    name: str = Field(min_length=1, max_length=MAX_NOMBRE)


class PlaylistCreate(PlaylistIn):
    track_ids: Ids = []


def _propia(playlist_id: int, user_id: int):
    row = q1("SELECT * FROM playlists WHERE id = ? AND user_id = ?", (playlist_id, user_id))
    if row is None:
        raise HTTPException(404, "Lista no encontrada.")
    return row


def _exigir_nombre_libre(nombre: str, user_id: int, excepto: int = 0) -> None:
    if q1("SELECT 1 FROM playlists WHERE user_id = ? AND id != ? AND minusculas(name) = ?",
          (user_id, excepto, minusculas(nombre))):
        raise HTTPException(409, "Ya tienes una lista con ese nombre.")


@router.get("")
def list_playlists(track_id: int | None = Query(None, ge=1, le=2 ** 63 - 1), user=Depends(current_user)):
    """Listas del usuario. Con track_id indica en cuáles está ese tema (`contains`)."""
    return {"playlists": resumen(PROPIAS, "p.id, p.name, p.created_at, p.updated_at", "p.user_id = ?",
                                 "p.updated_at DESC, p.id DESC", track_id, user["id"]),
            "max_playlists": MAX_LISTAS, "max_tracks": MAX_TEMAS}


@router.post("", status_code=201)
def create_playlist(data: PlaylistCreate, user=Depends(current_user)):
    nombre = exigir_nombre(data.name)
    with transaccion():
        _exigir_nombre_libre(nombre, user["id"])
        return crear_propia(user["id"], nombre, data.track_ids)


@router.get("/{playlist_id}")
def get_playlist(playlist_id: IdRuta, user=Depends(current_user)):
    lista = _propia(playlist_id, user["id"])
    contenido = temas(PROPIAS, playlist_id)
    return {"id": lista["id"], "name": lista["name"], "created_at": lista["created_at"],
            "updated_at": lista["updated_at"], "track_count": len(contenido),
            "duration": sum(t["duration"] or 0 for t in contenido), "tracks": contenido}


@router.put("/{playlist_id}")
def rename_playlist(playlist_id: IdRuta, data: PlaylistIn, user=Depends(current_user)):
    nombre = exigir_nombre(data.name)
    with transaccion():
        _propia(playlist_id, user["id"])
        _exigir_nombre_libre(nombre, user["id"], excepto=playlist_id)
        execute("UPDATE playlists SET name = ?, updated_at = datetime('now') WHERE id = ?", (nombre, playlist_id))
    return {"ok": True, "name": nombre}


@router.delete("/{playlist_id}")
def delete_playlist(playlist_id: IdRuta, user=Depends(current_user)):
    _propia(playlist_id, user["id"])
    execute("DELETE FROM playlists WHERE id = ? AND user_id = ?", (playlist_id, user["id"]))
    return {"ok": True}


@router.post("/{playlist_id}/copy", status_code=201)
def duplicate_playlist(playlist_id: IdRuta, user=Depends(current_user)):
    with transaccion():
        lista = _propia(playlist_id, user["id"])
        return crear_propia(user["id"], nombre_para_copia(lista["name"], user["id"]), ids_de(PROPIAS, playlist_id))


@router.post("/{playlist_id}/tracks")
def add_tracks(playlist_id: IdRuta, data: TracksIn, user=Depends(current_user)):
    with transaccion():
        _propia(playlist_id, user["id"])
        resultado = agregar(PROPIAS, playlist_id, data.track_ids)
    if resultado["missing"] == len(set(data.track_ids)):
        raise HTTPException(404, "Tema no encontrado.")
    return resultado


@router.delete("/{playlist_id}/tracks/{track_id}")
def remove_track(playlist_id: IdRuta, track_id: IdRuta, user=Depends(current_user)):
    with transaccion():
        _propia(playlist_id, user["id"])
        quitar(PROPIAS, playlist_id, track_id)
    return {"ok": True}


@router.put("/{playlist_id}/order")
def reorder_tracks(playlist_id: IdRuta, data: TracksIn, user=Depends(current_user)):
    """Recibe todos los temas de la lista en su nuevo orden."""
    with transaccion():
        _propia(playlist_id, user["id"])
        ordenar(PROPIAS, playlist_id, data.track_ids)
    return {"ok": True}
