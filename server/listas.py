"""Lógica común de las listas privadas de cada usuario y las compartidas del portal.
Ambas usan las mismas columnas en tablas distintas; los nombres de tabla son
constantes de este módulo y todos los valores van parametrizados."""
import re
from typing import Annotated, NamedTuple

from fastapi import HTTPException, Path
from pydantic import BaseModel, Field

from .database import execute, get_db, minusculas, q, q1
from .routers.tracks import TRACK_SELECT, _track_dict

MAX_LISTAS = 100
MAX_TEMAS = 1000
MAX_NOMBRE = 80
MAX_DESCRIPCION = 300

Id = Annotated[int, Field(ge=1, le=2 ** 63 - 1)]
IdRuta = Annotated[int, Path(ge=1, le=2 ** 63 - 1)]
Ids = Annotated[list[Id], Field(max_length=MAX_TEMAS)]


class TracksIn(BaseModel):
    track_ids: Ids = Field(min_length=1)


class Tablas(NamedTuple):
    listas: str
    temas: str


PROPIAS = Tablas("playlists", "playlist_tracks")
COMPARTIDAS = Tablas("shared_playlists", "shared_playlist_tracks")


def limpiar(texto: str) -> str:
    return " ".join("".join(c if c.isprintable() else " " for c in texto).split())


def exigir_nombre(texto: str) -> str:
    nombre = limpiar(texto)
    if not nombre:
        raise HTTPException(400, "Escribe un nombre para la lista.")
    return nombre


def resumen(tb: Tablas, columnas: str, filtro: str, orden: str, track_id: int | None, *params) -> list[dict]:
    """Listas con su número de temas, duración y si contienen `track_id` (`contains`)."""
    return [{**dict(r), "contains": bool(r["contains"])} for r in q(
        f"""SELECT {columnas}, COUNT(t.id) AS track_count,
                   IFNULL(SUM(t.duration_seconds), 0) AS duration,
                   MAX(t.id IS NOT NULL AND t.id = ?) AS contains
            FROM {tb.listas} p
            LEFT JOIN {tb.temas} pt ON pt.playlist_id = p.id
            LEFT JOIN tracks t ON t.id = pt.track_id
            WHERE {filtro} GROUP BY p.id ORDER BY {orden}""", (track_id or 0, *params))]


def temas(tb: Tablas, playlist_id: int) -> list[dict]:
    return [_track_dict(r) for r in q(
        TRACK_SELECT + f" JOIN {tb.temas} pt ON pt.track_id = t.id "
        "WHERE pt.playlist_id = ? ORDER BY pt.position", (playlist_id,))]


def ids_de(tb: Tablas, playlist_id: int) -> list[int]:
    return [r["track_id"] for r in q(
        f"SELECT track_id FROM {tb.temas} WHERE playlist_id = ? ORDER BY position", (playlist_id,))]


def existentes(track_ids: list[int]) -> set[int]:
    marcas = ",".join("?" * len(track_ids))  # solo signos de interrogación
    return {r["id"] for r in q(f"SELECT id FROM tracks WHERE id IN ({marcas})", tuple(track_ids))}


def tocar(tb: Tablas, playlist_id: int) -> None:
    execute(f"UPDATE {tb.listas} SET updated_at = datetime('now') WHERE id = ?", (playlist_id,))


# Las funciones que siguen se llaman dentro de una transacción

def agregar(tb: Tablas, playlist_id: int, track_ids: list[int]) -> dict:
    """Añade al final, en orden y sin repetir."""
    pedidos = list(dict.fromkeys(track_ids))
    actuales = set(ids_de(tb, playlist_id))
    validos = existentes(pedidos)
    nuevos = [t for t in pedidos if t in validos and t not in actuales]
    if len(actuales) + len(nuevos) > MAX_TEMAS:
        raise HTTPException(409, f"Una lista admite como máximo {MAX_TEMAS:,} temas.")
    ultima = q1(f"SELECT IFNULL(MAX(position), 0) AS p FROM {tb.temas} WHERE playlist_id = ?",
                (playlist_id,))["p"]
    get_db().executemany(
        f"INSERT INTO {tb.temas} (playlist_id, track_id, position) VALUES (?,?,?)",
        [(playlist_id, t, ultima + i) for i, t in enumerate(nuevos, 1)])
    if nuevos:
        tocar(tb, playlist_id)
    return {"added": len(nuevos), "skipped": sum(t in actuales for t in pedidos),
            "missing": len(pedidos) - len(validos), "track_count": len(actuales) + len(nuevos)}


def quitar(tb: Tablas, playlist_id: int, track_id: int) -> None:
    borrados = get_db().execute(f"DELETE FROM {tb.temas} WHERE playlist_id = ? AND track_id = ?",
                                (playlist_id, track_id)).rowcount
    if not borrados:
        raise HTTPException(404, "Ese tema no está en la lista.")
    tocar(tb, playlist_id)


def ordenar(tb: Tablas, playlist_id: int, track_ids: list[int]) -> None:
    if sorted(track_ids) != sorted(ids_de(tb, playlist_id)):
        raise HTTPException(409, "La lista cambió en otra ventana. Vuelve a abrirla.")
    get_db().executemany(f"UPDATE {tb.temas} SET position = ? WHERE playlist_id = ? AND track_id = ?",
                         [(i, playlist_id, t) for i, t in enumerate(track_ids, 1)])
    tocar(tb, playlist_id)


def crear_propia(user_id: int, nombre: str, track_ids: list[int]) -> dict:
    if q1("SELECT COUNT(*) AS n FROM playlists WHERE user_id = ?", (user_id,))["n"] >= MAX_LISTAS:
        raise HTTPException(409, f"Puedes tener como máximo {MAX_LISTAS} listas.")
    pid = execute("INSERT INTO playlists (user_id, name) VALUES (?,?)", (user_id, nombre))
    return {"id": pid, "name": nombre, **agregar(PROPIAS, pid, track_ids)}


def nombre_para_copia(nombre: str, user_id: int) -> str:
    """El mismo nombre si está libre; si no, «Nombre (2)», «Nombre (3)»…"""
    usados = {minusculas(r["name"]) for r in q("SELECT name FROM playlists WHERE user_id = ?", (user_id,))}
    if minusculas(nombre) not in usados:
        return nombre
    # Al duplicar «Nombre (2)» se continúa la serie en vez de crear «Nombre (2) (2)»
    m = re.fullmatch(r"(.+) \((\d{1,4})\)", nombre)
    if m and minusculas(m[1]) in usados:
        nombre = m[1]
    n = 2
    while True:
        sufijo = f" ({n})"
        candidato = nombre[:MAX_NOMBRE - len(sufijo)].rstrip() + sufijo
        if minusculas(candidato) not in usados:
            return candidato
        n += 1
