"""Biblioteca: listado con filtros/orden/búsqueda, metadatos y conteo de reproducciones."""
import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Response

from .. import ritmo
from ..database import execute, q, q1, sin_acentos
from ..media_processing import reintentar, safe_media_path
from ..security import current_user

log = logging.getLogger("portal.tracks")
router = APIRouter(prefix="/api", tags=["tracks"])

# El id desempata: así las páginas y la cola completa (/tracks/ids) llevan el mismo orden
SORTS = {
    "title": "t.title COLLATE NOCASE ASC, t.id ASC",
    "artist": "ar.name COLLATE NOCASE ASC, t.title COLLATE NOCASE ASC, t.id ASC",
    "year": "t.year DESC, t.title COLLATE NOCASE ASC, t.id ASC",
    "plays": "t.play_count DESC, t.title COLLATE NOCASE ASC, t.id ASC",
    "recent": "t.created_at DESC, t.id DESC",
}
MAX_LOTE = 100
INTENTOS_AZAR = 8

TRACK_SELECT = """
SELECT t.id, t.title, t.year, t.duration_seconds, t.play_count, t.created_at,
       t.video_path IS NOT NULL AS has_video,
       t.cover_path IS NOT NULL AS has_cover, t.audio_extracted,
       ar.id AS artist_id, ar.name AS artist,
       al.id AS album_id, al.title AS album,
       g.id AS genre_id, g.name AS genre
FROM tracks t
JOIN artists ar ON ar.id = t.artist_id
LEFT JOIN albums al ON al.id = t.album_id
LEFT JOIN genres g ON g.id = t.genre_id
"""


def _track_dict(r) -> dict:
    return {
        "id": r["id"], "title": r["title"], "year": r["year"],
        "duration": r["duration_seconds"], "play_count": r["play_count"],
        "has_video": bool(r["has_video"]), "has_cover": bool(r["has_cover"]),
        "audio_extracted": bool(r["audio_extracted"]),
        "artist": r["artist"], "artist_id": r["artist_id"],
        "album": r["album"], "album_id": r["album_id"],
        "genre": r["genre"], "genre_id": r["genre_id"],
        "created_at": r["created_at"],
    }


class Filtros:
    """Lo que se ve en la biblioteca: filtros, búsqueda y orden."""

    def __init__(
        self,
        genre_id: int | None = Query(None, ge=1),
        artist_id: int | None = Query(None, ge=1),
        album_id: int | None = Query(None, ge=1),
        q_text: str | None = Query(None, alias="q", max_length=100),
        sort: str = Query("recent"),
    ) -> None:
        if sort not in SORTS:
            raise HTTPException(400, "Orden no válido.")
        self.order = SORTS[sort]
        where, params = [], []
        if genre_id:
            where.append("t.genre_id = ?"); params.append(genre_id)
        if artist_id:
            where.append("t.artist_id = ?"); params.append(artist_id)
        if album_id:
            where.append("t.album_id = ?"); params.append(album_id)
        if q_text and q_text.strip():
            # Texto literal sin acentos ni mayúsculas; artistas y álbumes se evalúan una vez cada uno
            where.append("""(instr(sin_acentos(t.title), ?) > 0
                            OR t.artist_id IN (SELECT id FROM artists WHERE instr(sin_acentos(name), ?) > 0)
                            OR t.album_id IN (SELECT id FROM albums WHERE instr(sin_acentos(title), ?) > 0))""")
            params += [sin_acentos(q_text.strip())] * 3
        self.where = " WHERE " + " AND ".join(where) if where else ""
        self.params = tuple(params)


@router.get("/tracks")
def list_tracks(
    user=Depends(current_user),
    f: Filtros = Depends(),
    page: int = Query(1, ge=1, le=1_000_000),
    per_page: int = Query(100, ge=1, le=200),
):
    # Conteo total (mismos filtros, sin la paginación) para la navegación
    total = q1("SELECT COUNT(*) AS n FROM tracks t JOIN artists ar ON ar.id = t.artist_id" + f.where, f.params)["n"]
    rows = q(f"{TRACK_SELECT}{f.where} ORDER BY {f.order} LIMIT ? OFFSET ?",
             (*f.params, per_page, (page - 1) * per_page))
    total_pages = (total + per_page - 1) // per_page if total else 0
    return {
        "tracks": [_track_dict(r) for r in rows],
        "page": page,
        "per_page": per_page,
        "total": total,
        "total_pages": total_pages,
        "has_next": page < total_pages,
        "has_prev": page > 1,
    }


@router.get("/tracks/ids")
def list_ids(user=Depends(current_user), f: Filtros = Depends()):
    """La cola completa: los ids de todas las páginas, en el orden de la lista."""
    return {"ids": [r["id"] for r in q(
        f"SELECT t.id FROM tracks t JOIN artists ar ON ar.id = t.artist_id{f.where} ORDER BY {f.order}", f.params)]}


@router.get("/tracks/lote")
def get_batch(user=Depends(current_user), ids: str = Query(max_length=2000, pattern=r"^[0-9]{1,18}(,[0-9]{1,18})*$")):
    """Datos de varios temas (ids separados por comas). Los que ya no existen se omiten."""
    pedidos = list(dict.fromkeys(int(i) for i in ids.split(",")))
    if len(pedidos) > MAX_LOTE:
        raise HTTPException(400, f"Se admiten {MAX_LOTE} temas por petición.")
    marcas = ",".join("?" * len(pedidos))
    temas = {r["id"]: _track_dict(r) for r in q(f"{TRACK_SELECT} WHERE t.id IN ({marcas})", tuple(pedidos))}
    return {"tracks": [temas[i] for i in pedidos if i in temas]}


@router.get("/tracks/azar")
def get_random(user=Depends(current_user)):
    """Un tema al azar de toda la biblioteca, con sus archivos en su lugar. Deja fuera los
    audiolibros reconocibles por su género, álbum, artista o título. 204: no hay ninguno."""
    libro = " OR ".join(f"instr(sin_acentos({c}), '{p}') > 0"
                        for c in ("g.name", "al.title", "ar.name", "t.title") for p in ("audiolibro", "audiobook"))
    candidatos = q(f"""SELECT t.id, t.audio_path, t.video_path FROM tracks t JOIN artists ar ON ar.id = t.artist_id
                       LEFT JOIN albums al ON al.id = t.album_id LEFT JOIN genres g ON g.id = t.genre_id
                       WHERE NOT ({libro}) ORDER BY RANDOM() LIMIT {INTENTOS_AZAR}""")
    try:
        elegido = next((r["id"] for r in candidatos if _completo(r)), None)
    except OSError:
        log.exception("El almacenamiento no respondió al elegir un tema al azar")
        elegido = None
    tema = q1(TRACK_SELECT + " WHERE t.id = ?", (elegido,))
    return _track_dict(tema) if tema else Response(status_code=204)


def _completo(r) -> bool:
    try:
        rutas = [safe_media_path(rel) for rel in (r["audio_path"], r["video_path"]) if rel]
    except ValueError:
        return False
    return bool(rutas) and all(reintentar(ruta.is_file) for ruta in rutas)


@router.get("/tracks/{track_id}")
def get_track(track_id: int, user=Depends(current_user)):
    r = q1(TRACK_SELECT + " WHERE t.id = ?", (track_id,))
    if r is None:
        raise HTTPException(404, "Tema no encontrado.")
    return _track_dict(r)


@router.get("/tracks/{track_id}/ritmo")
def get_ritmo(track_id: Annotated[int, Path(ge=1, le=2 ** 63 - 1)], user=Depends(current_user)):
    """Envolvente del tema (formato en server/ritmo.py). 202: se está calculando,
    vuelve a preguntar; 204: no se puede obtener. Nunca espera el cálculo."""
    r = q1("SELECT audio_path, video_path FROM tracks WHERE id = ?", (track_id,))
    if r is None:
        raise HTTPException(404, "Tema no encontrado.")
    rel = r["audio_path"] or r["video_path"]
    datos, pendiente = ritmo.obtener(rel) if rel else (None, False)
    if datos:
        return Response(datos, media_type="application/octet-stream")
    return Response(status_code=202, headers={"Retry-After": "2"}) if pendiente else Response(status_code=204)


@router.get("/meta")
def meta(user=Depends(current_user)):
    return {
        "genres": [dict(r) for r in q("SELECT id, name FROM genres ORDER BY name COLLATE NOCASE")],
        "artists": [dict(r) for r in q(
            "SELECT ar.id, ar.name, COUNT(t.id) AS tracks FROM artists ar "
            "LEFT JOIN tracks t ON t.artist_id = ar.id GROUP BY ar.id ORDER BY ar.name COLLATE NOCASE")],
        "albums": [dict(r) for r in q(
            "SELECT al.id, al.title, al.year, ar.name AS artist FROM albums al "
            "LEFT JOIN artists ar ON ar.id = al.artist_id ORDER BY al.title COLLATE NOCASE")],
    }


@router.post("/tracks/{track_id}/play")
def register_play(track_id: int, user=Depends(current_user)):
    """Incrementa play_count con protección anti doble conteo (1 evento por sesión/5 min)."""
    if q1("SELECT id FROM tracks WHERE id = ?", (track_id,)) is None:
        raise HTTPException(404, "Tema no encontrado.")
    recent = q1(
        """SELECT id FROM play_events WHERE track_id = ? AND user_id = ?
           AND played_at > datetime('now', '-5 minutes') ORDER BY id DESC LIMIT 1""",
        (track_id, user["id"]),
    )
    if recent:
        return {"counted": False}
    execute("INSERT INTO play_events (track_id, user_id) VALUES (?,?)", (track_id, user["id"]))
    execute("UPDATE tracks SET play_count = play_count + 1 WHERE id = ?", (track_id,))
    return {"counted": True}
