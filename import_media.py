"""Importador masivo de medios locales con FUSIÓN de modalidades.
Uso: python import_media.py /ruta/a/carpeta [--genre "Rock"]

Cada canción aparece UNA sola vez en la biblioteca aunque exista en dos
archivos (video MP4 y audio extraído): la coincidencia por título+artista
adjunta el video al tema existente o reemplaza el audio extraído por el
original. Pipeline idéntico a la subida web: extensión permitida, magic
bytes, ffprobe, hash anti-duplicado, extracción de audio y portada."""
import argparse
import os
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from server.database import execute, init_db, q1  # noqa: E402
from server.library import UNKNOWN_ARTIST, ingest  # noqa: E402
from server.media_processing import (  # noqa: E402
    ALLOWED_MEDIA_EXT, ensure_dirs, ffprobe_info, magic_matches_extension,
)

try:
    from mutagen.id3 import ID3  # respeta Encoding.LATIN1 del ID3 (ffprobe NO lo respeta)
except Exception:  # pragma: no cover - fallback si mutagen no está
    ID3 = None


def _id3_tags(path: Path) -> dict | None:
    """Lee los tags ID3 con mutagen, que respeta la codificación (LATIN1/UTF-16/UTF-8).
    ffprobe (via ffprobe_info) ignora LATIN1 y convierte el acento a U+FFFD (?)."""
    if ID3 is None or path.suffix.lower() not in (".mp3",):
        return None
    try:
        id3 = ID3(path)
        def g(frame):
            v = id3.get(frame)
            return str(v).strip() if v else ""
        return {
            "title": g("TIT2"),
            "artist": g("TPE1") or g("TPE2"),
            "album": g("TALB"),
            "year": g("TDRL") or g("TYER"),
        }
    except Exception:
        return None


def _ffprobe_tags(info: dict) -> dict:
    return {k.lower(): v for k, v in (info.get("format", {}).get("tags") or {}).items()}


def tags_from(info: dict, path: Path) -> dict:
    # Preferencia: mutagen (respeta LATIN1/UTF-16/UTF-8) -> sin U+FFFD.
    # Fallback: ffprobe (puede corromper acentos LATIN1 con U+FFFD ?).
    id3 = _id3_tags(path)
    tags = id3 if id3 and (id3.get("title") or id3.get("artist")) else _ffprobe_tags(info)
    return {
        "title": (tags.get("title") or path.stem).strip(),
        "artist": (tags.get("artist") or tags.get("album_artist") or UNKNOWN_ARTIST).strip(),
        "album": (tags.get("album") or "").strip(),
        "year": _year(tags.get("date") or tags.get("year")),
    }


def _year(v) -> int | None:
    try:
        y = int(str(v)[:4])
        return y if 1900 <= y <= 2100 else None
    except (TypeError, ValueError):
        return None


def import_file(path: Path, genre_id: int | None) -> str:
    ext = path.suffix.lower()
    if ext not in ALLOWED_MEDIA_EXT:
        return "rechazado (extensión)"
    with open(path, "rb") as f:
        head = f.read(16)
    if not magic_matches_extension(head, ext):
        return "rechazado (magic bytes)"
    info = ffprobe_info(path)
    if info is None:
        return "rechazado (ffprobe)"

    # Copia a temporal para no mover el original del usuario
    fd, tmp_name = tempfile.mkstemp(suffix=ext)
    os.close(fd)
    # Copy con reintento: CIFS (NAS) da stale handles intermitentes bajo carga.
    # copy_file_range/copy2 fallan cross-device; el reintento resuelve el stale transitorio.
    import time as _time
    for _attempt in range(6):
        try:
            shutil.copy(path, tmp_name)
            break
        except OSError as _e:
            if _attempt == 5:
                raise
            _time.sleep(2.0 * (_attempt + 1))
    tmp = Path(tmp_name)
    try:
        meta = tags_from(info, path)
        _tid, result = ingest(tmp, ext, info, title=meta["title"], artist=meta["artist"],
                              album=meta["album"], year=meta["year"], genre_id=genre_id)
        return result
    finally:
        if tmp.exists():
            tmp.unlink(missing_ok=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="Importa una carpeta de medios al portal.")
    parser.add_argument("folder", help="Carpeta con archivos mp4/mp3/m4a/flac")
    parser.add_argument("--genre", help="Género a asignar (se crea si no existe)")
    args = parser.parse_args()

    init_db()
    ensure_dirs()
    folder = Path(args.folder).expanduser().resolve()
    if not folder.is_dir():
        print(f"No es una carpeta: {folder}")
        sys.exit(1)

    genre_id = None
    if args.genre:
        row = q1("SELECT id FROM genres WHERE name = ?", (args.genre,))
        genre_id = row["id"] if row else execute("INSERT INTO genres (name) VALUES (?)", (args.genre,))

    # Los videos primero: así cada tema nace con su video y el audio suelto
    # posterior se fusiona (o se descarta) en lugar de crear una entrada aparte.
    files = [p for p in sorted(folder.rglob("*")) if p.is_file()]
    files.sort(key=lambda p: 0 if p.suffix.lower() == ".mp4" else 1)

    stats: dict[str, int] = {}
    for path in files:
        try:
            result = import_file(path, genre_id)
        except OSError as e:  # se informa y sigue con los demás; basta volver a ejecutar
            print(f"  {path.name}: {e}", file=sys.stderr)
            result = "error de almacenamiento (vuelve a intentarlo)"
        stats[result] = stats.get(result, 0) + 1
        print(f"  {path.name}: {result}")

    print("\nResumen:")
    for k, v in sorted(stats.items()):
        print(f"  {k}: {v}")


if __name__ == "__main__":
    main()
