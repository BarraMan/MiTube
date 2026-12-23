"""Capa de base de datos SQLite: conexiones con PRAGMAs seguros y helpers parametrizados."""
import os
import secrets
import sqlite3
import threading
import unicodedata
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
# MITUBE_DB permite ubicar la BD en un volumen (Docker) o ruta personalizada
DB_PATH = Path(os.environ.get("MITUBE_DB", BASE_DIR / "portal.db"))
SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"
MEDIA_DIR = Path(os.environ.get("MITUBE_MEDIA", BASE_DIR / "media"))

_local = threading.local()


@lru_cache(maxsize=65536)
def sin_acentos(texto: str | None) -> str:
    """Clave de búsqueda: minúsculas y sin acentos (Ñ/ñ/n y Á/á/a coinciden).
    La caché cubre títulos, artistas y álbumes de una biblioteca grande, así que
    recorrerla en cada búsqueda cuesta milisegundos sin tocar el esquema."""
    if not texto:
        return ""
    if texto.isascii():
        return texto.lower()
    base = unicodedata.normalize("NFKD", texto)
    return "".join(c for c in base if not unicodedata.combining(c)).casefold()


def minusculas(texto: str | None) -> str:
    """Clave de identidad: ignora mayúsculas también fuera de ASCII (Ñ/ñ, Á/á),
    pero conserva los acentos: 'Papa' y 'Papá' siguen siendo distintos."""
    return unicodedata.normalize("NFC", unicodedata.normalize("NFC", texto or "").casefold())


def get_db() -> sqlite3.Connection:
    """Una conexión por hilo, con WAL y foreign keys activados."""
    conn = getattr(_local, "conn", None)
    if conn is None:
        conn = sqlite3.connect(DB_PATH, timeout=15)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA busy_timeout = 15000")
        conn.create_function("sin_acentos", 1, sin_acentos, deterministic=True)
        conn.create_function("minusculas", 1, minusculas, deterministic=True)
        _local.conn = conn
    return conn


def init_db() -> None:
    conn = get_db()
    conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
    # Migraciones defensivas para BD creadas con versiones anteriores del esquema
    for ddl in (
        "ALTER TABLE tracks ADD COLUMN video_hash_sha256 TEXT",
        "ALTER TABLE tracks ADD COLUMN audio_extracted INTEGER NOT NULL DEFAULT 0",
    ):
        try:
            conn.execute(ddl)
        except sqlite3.OperationalError:
            pass  # la columna ya existe
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_tracks_video_hash ON tracks(video_hash_sha256)")
    # Las versiones anteriores ponían el token de sesión en las URL (y en los logs):
    # esas sesiones se cierran una sola vez.
    if q1("SELECT 1 FROM settings WHERE key = 'sesiones_solo_cookie'") is None:
        conn.execute("DELETE FROM sessions")
        conn.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('sesiones_solo_cookie', '1')")
    # Clave con la que se firman los enlaces para el televisor (server/enlaces.py)
    conn.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('clave_enlaces', ?)", (secrets.token_hex(32),))
    conn.commit()


def q(sql: str, params: tuple = ()) -> list[sqlite3.Row]:
    """SELECT parametrizado."""
    return get_db().execute(sql, params).fetchall()


def q1(sql: str, params: tuple = ()) -> sqlite3.Row | None:
    return get_db().execute(sql, params).fetchone()


def execute(sql: str, params: tuple = ()) -> int:
    """INSERT/UPDATE/DELETE parametrizado. Devuelve lastrowid."""
    conn = get_db()
    if conn.in_transaction:  # dentro de transaccion(): confirma quien la abrió
        return conn.execute(sql, params).lastrowid
    try:
        cur = conn.execute(sql, params)
        conn.commit()
    except Exception:
        # Sin rollback, el hilo se quedaría con el bloqueo de escritura tomado
        conn.rollback()
        raise
    return cur.lastrowid


@contextmanager
def transaccion():
    """Agrupa lecturas y escrituras que deben ser atómicas frente a otros hilos."""
    conn = get_db()
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
        conn.commit()
    except BaseException:
        conn.rollback()
        raise


def get_setting(key: str, default: str = "") -> str:
    row = q1("SELECT value FROM settings WHERE key = ?", (key,))
    return row["value"] if row else default


def set_setting(key: str, value: str) -> None:
    execute("INSERT INTO settings (key, value) VALUES (?,?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (key, value))
