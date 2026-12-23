"""Listas de reproducción: privadas de cada usuario.
Toda consulta filtra por dueño; la lista de otra persona responde 404, igual
que una inexistente, para no revelar que existe."""
import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from pydantic import BaseModel, Field

from ..database import execute, get_db, minusculas, q, q1, transaccion
from ..security import current_user
from .tracks import TRACK_SELECT, _track_dict

log = logging.getLogger("portal.playlists")
router = APIRouter(prefix="/api/playlists", tags=["playlists"])

MAX_LISTAS = 100
MAX_TEMAS = 1000

Id = Annotated[int, Field(ge=1, le=2 ** 63 - 1)]
IdRuta = Annotated[int, Path(ge=1, le=2 ** 63 - 1)]
Ids = Annotated[list[Id], Field(max_length=MAX_TEMAS)]


class PlaylistIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)


class PlaylistCreate(PlaylistIn):
    track_ids: Ids = []


class TracksIn(BaseModel):
    track_ids: Ids = Field(min_length=1)


def _nombre(texto: str) -> str:
    nombre = " ".join("".join(c if c.isprintable() else " " for c in texto).split())
    if not nombre:
        raise HTTPException(400, "Escribe un nombre para la lista.")
    return nombre


def _propia(playlist_id: int, user_id: int):
    row = q1("SELECT * FROM playlists WHERE id = ? AND user_id = ?", (playlist_id, user_id))
    if row is None:
        raise HTTPException(404, "Lista no encontrada.")
    return row


def _exigir_nombre_libre(nombre: str, user_id: int, excepto: int = 0) -> None:
    if q1("SELECT 1 FROM playlists WHERE user_id = ? AND id != ? AND minusculas(name) = ?",
          (user_id, excepto, minusculas(nombre))):
        raise HTTPException(409, "Ya tienes una lista con ese nombre.")


def _agregar(playlist_id: int, track_ids: list[int]) -> dict:
    """Añade al final, en orden y sin repetir. Se llama dentro de una transacción."""
    pedidos = list(dict.fromkeys(track_ids))
    actuales = {r["track_id"] for r in q(
        "SELECT track_id FROM playlist_tracks WHERE playlist_id = ?", (playlist_id,))}
    marcas = ",".join("?" * len(pedidos))  # solo signos de interrogación
    existentes = {r["id"] for r in q(f"SELECT id FROM tracks WHERE id IN ({marcas})", tuple(pedidos))}
    nuevos = [t for t in pedidos if t in existentes and t not in actuales]
    if len(actuales) + len(nuevos) > MAX_TEMAS:
        raise HTTPException(409, f"Una lista admite como máximo {MAX_TEMAS:,} temas.")
    ultima = q1("SELECT IFNULL(MAX(position), 0) AS p FROM playlist_tracks WHERE playlist_id = ?",
                (playlist_id,))["p"]
    get_db().executemany(
        "INSERT INTO playlist_tracks (playlist_id, track_id, position) VALUES (?,?,?)",
        [(playlist_id, t, ultima + i) for i, t in enumerate(nuevos, 1)])
    if nuevos:
        _tocar(playlist_id)
    return {"added": len(nuevos), "skipped": sum(t in actuales for t in pedidos),
            "missing": len(pedidos) - len(existentes), "track_count": len(actuales) + len(nuevos)}


def _tocar(playlist_id: int) -> None:
    execute("UPDATE playlists SET updated_at = datetime('now') WHERE id = ?", (playlist_id,))


@router.get("")
def list_playlists(track_id: int | None = Query(None, ge=1, le=2 ** 63 - 1), user=Depends(current_user)):
    """Listas del usuario. Con track_id indica en cuáles está ese tema (`contains`)."""
    return {"playlists": [
        {**dict(r), "contains": bool(r["contains"])} for r in q(
            """SELECT p.id, p.name, p.created_at, p.updated_at, COUNT(t.id) AS track_count,
                      IFNULL(SUM(t.duration_seconds), 0) AS duration,
                      MAX(t.id IS NOT NULL AND t.id = ?) AS contains
               FROM playlists p
               LEFT JOIN playlist_tracks pt ON pt.playlist_id = p.id
               LEFT JOIN tracks t ON t.id = pt.track_id
               WHERE p.user_id = ? GROUP BY p.id ORDER BY p.updated_at DESC, p.id DESC""",
            (track_id or 0, user["id"]))],
        "max_playlists": MAX_LISTAS, "max_tracks": MAX_TEMAS}


@router.post("", status_code=201)
def create_playlist(data: PlaylistCreate, user=Depends(current_user)):
    nombre = _nombre(data.name)
    with transaccion():
        if q1("SELECT COUNT(*) AS n FROM playlists WHERE user_id = ?", (user["id"],))["n"] >= MAX_LISTAS:
            raise HTTPException(409, f"Puedes tener como máximo {MAX_LISTAS} listas.")
        _exigir_nombre_libre(nombre, user["id"])
        pid = execute("INSERT INTO playlists (user_id, name) VALUES (?,?)", (user["id"], nombre))
        resultado = _agregar(pid, data.track_ids)
    return {"id": pid, "name": nombre, **resultado}


@router.get("/{playlist_id}")
def get_playlist(playlist_id: IdRuta, user=Depends(current_user)):
    lista = _propia(playlist_id, user["id"])
    temas = [_track_dict(r) for r in q(
        TRACK_SELECT + " JOIN playlist_tracks pt ON pt.track_id = t.id "
        "WHERE pt.playlist_id = ? ORDER BY pt.position", (playlist_id,))]
    return {"id": lista["id"], "name": lista["name"], "created_at": lista["created_at"],
            "updated_at": lista["updated_at"], "track_count": len(temas),
            "duration": sum(t["duration"] or 0 for t in temas), "tracks": temas}


@router.put("/{playlist_id}")
def rename_playlist(playlist_id: IdRuta, data: PlaylistIn, user=Depends(current_user)):
    nombre = _nombre(data.name)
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


@router.post("/{playlist_id}/tracks")
def add_tracks(playlist_id: IdRuta, data: TracksIn, user=Depends(current_user)):
    with transaccion():
        _propia(playlist_id, user["id"])
        resultado = _agregar(playlist_id, data.track_ids)
    if resultado["missing"] == len(set(data.track_ids)):
        raise HTTPException(404, "Tema no encontrado.")
    return resultado


@router.delete("/{playlist_id}/tracks/{track_id}")
def remove_track(playlist_id: IdRuta, track_id: IdRuta, user=Depends(current_user)):
    with transaccion() as conn:
        _propia(playlist_id, user["id"])
        borrados = conn.execute("DELETE FROM playlist_tracks WHERE playlist_id = ? AND track_id = ?",
                                (playlist_id, track_id)).rowcount
        if not borrados:
            raise HTTPException(404, "Ese tema no está en la lista.")
        _tocar(playlist_id)
    return {"ok": True}


@router.put("/{playlist_id}/order")
def reorder_tracks(playlist_id: IdRuta, data: TracksIn, user=Depends(current_user)):
    """Recibe todos los temas de la lista en su nuevo orden."""
    with transaccion() as conn:
        _propia(playlist_id, user["id"])
        actuales = sorted(r["track_id"] for r in q(
            "SELECT track_id FROM playlist_tracks WHERE playlist_id = ?", (playlist_id,)))
        if sorted(data.track_ids) != actuales:
            raise HTTPException(409, "La lista cambió en otra ventana. Vuelve a abrirla.")
        conn.executemany("UPDATE playlist_tracks SET position = ? WHERE playlist_id = ? AND track_id = ?",
                         [(i, playlist_id, t) for i, t in enumerate(data.track_ids, 1)])
        _tocar(playlist_id)
    return {"ok": True}
