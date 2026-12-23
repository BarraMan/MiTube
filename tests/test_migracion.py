"""Una BD de la versión anterior se actualiza sin perder datos y admite volver atrás."""
import sqlite3
from pathlib import Path

import pytest
from conftest import CLAVE

ESQUEMA_ANTERIOR = Path(__file__).parent / "esquema_anterior.sql"


def volcado(ruta):
    con = sqlite3.connect(ruta)
    tablas = ("users", "genres", "artists", "albums", "tracks", "play_events")
    try:
        return {t: con.execute(f"SELECT * FROM {t} ORDER BY id").fetchall() for t in tablas}
    finally:
        con.close()


@pytest.fixture
def bd_anterior(otro_servidor):
    from argon2 import PasswordHasher
    s = otro_servidor()
    con = sqlite3.connect(s.db)
    con.executescript(ESQUEMA_ANTERIOR.read_text(encoding="utf-8"))
    con.executescript("""
        INSERT INTO genres (name) VALUES ('Rock');
        INSERT INTO artists (name) VALUES ('Ñandú'), ('ñandú');
        INSERT INTO albums (title, artist_id) VALUES ('Uno', 1);
        INSERT INTO tracks (title, artist_id, album_id, genre_id, audio_path) VALUES ('Tema', 1, 1, 1, 'audio/a.m4a');
        INSERT INTO play_events (track_id) VALUES (1);
        UPDATE settings SET value = '1' WHERE key = 'public_registration';
    """)
    con.execute("INSERT INTO users (username, email, password_hash, role) VALUES ('admin','a@b.mx',?,'admin')",
                (PasswordHasher().hash(CLAVE),))
    con.execute("INSERT INTO sessions (token_hash, user_id, expires_at) VALUES ('vieja', 1, '2099-01-01 00:00:00')")
    con.commit()
    con.close()
    return s


def test_migracion_con_datos(bd_anterior):
    s = bd_anterior
    antes = volcado(s.db)
    s.arrancar()
    assert volcado(s.db) == antes
    assert s.sql("SELECT COUNT(*) FROM sessions") == [(0,)]  # se cierran una sola vez
    with s.entrar() as a:
        # El valor de registro que ya tenía la instalación se respeta
        assert a.get("/api/auth/config").json() == {"public_registration": True}
        assert a.post("/api/playlists", json={"name": "Primera", "track_ids": [1]}).status_code == 201
        s.parar()
        s.arrancar()  # segunda ejecución: no repite nada
        a.base_url = s.url
        assert a.get("/api/playlists").json()["playlists"][0]["track_count"] == 1
    assert s.sql("PRAGMA integrity_check") == [("ok",)]
    assert s.sql("PRAGMA foreign_key_check") == []


def test_una_version_anterior_puede_usar_la_bd_migrada(bd_anterior):
    s = bd_anterior
    s.arrancar()
    with s.entrar() as a:
        a.post("/api/playlists", json={"name": "Queda", "track_ids": [1]})
    s.parar()
    con = sqlite3.connect(s.db)  # conexión sin las funciones de la versión nueva
    con.execute("PRAGMA foreign_keys = ON")
    con.executescript(ESQUEMA_ANTERIOR.read_text(encoding="utf-8"))
    con.execute("INSERT INTO tracks (title, artist_id, audio_path) VALUES ('Otro', 1, 'audio/b.m4a')")
    con.execute("DELETE FROM tracks WHERE id = 1")
    assert con.execute("SELECT COUNT(*) FROM playlist_tracks").fetchone() == (0,)
    con.commit()
    con.close()
