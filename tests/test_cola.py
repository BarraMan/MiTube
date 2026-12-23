"""Cola de reproducción: orden completo, datos por lote, tema al azar y modos (cola.js)."""
import shutil
import sqlite3
import subprocess
import time

import pytest
from conftest import RAIZ, Servidor

MITAD = 12_500


@pytest.mark.skipif(not shutil.which("node"), reason="requiere Node")
def test_modos_de_reproduccion():
    r = subprocess.run(["node", "--test", "tests/cola.test.mjs"], cwd=RAIZ, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr


@pytest.fixture(scope="module")
def grande(tmp_path_factory):
    """25,000 temas con muchos empates en título y año."""
    s = Servidor(tmp_path_factory.mktemp("cola"))
    assert s.python("seed.py").returncode == 0
    con = sqlite3.connect(s.db)
    con.executemany("INSERT INTO artists (id, name) VALUES (?,?)", [(i, f"Artista {i}") for i in range(1, 101)])
    con.executemany("INSERT INTO tracks (title, year, artist_id, audio_path) VALUES (?,?,?,'audio/x.m4a')",
                    [(f"Canción {i % 9}", 2000 + i % 5, i % 100 + 1) for i in range(2 * MITAD)])
    con.commit()
    con.close()
    yield s.arrancar()
    s.parar()


@pytest.mark.parametrize("orden", ["recent", "title", "artist", "year", "plays"])
def test_ids_coincide_con_las_paginas(grande, orden):
    with grande.entrar() as c:
        t = time.perf_counter()
        ids = c.get("/api/tracks/ids", params={"sort": orden}).json()["ids"]
        assert time.perf_counter() - t < 2
        assert len(ids) == len(set(ids)) == 2 * MITAD
        for pagina in (1, 2, 77, 125):
            r = c.get("/api/tracks", params={"sort": orden, "page": pagina, "per_page": 200}).json()
            assert [x["id"] for x in r["tracks"]] == ids[(pagina - 1) * 200:pagina * 200]


def test_ids_respeta_filtros_y_busqueda(grande):
    with grande.entrar() as c:
        for filtro in ({"artist_id": 7}, {"q": "cancion 3"}, {"q": "ARTISTA 42", "sort": "title"}, {"q": "nada de nada"}):
            total = c.get("/api/tracks", params=filtro).json()["total"]
            assert len(c.get("/api/tracks/ids", params=filtro).json()["ids"]) == total
        assert c.get("/api/tracks/ids", params={"sort": "otro"}).status_code == 400


def test_lote(grande):
    with grande.entrar() as c:
        ids = c.get("/api/tracks/ids").json()["ids"]
        pedidos = [ids[9], ids[500], 10 ** 17, ids[3], ids[9]]
        temas = c.get("/api/tracks/lote", params={"ids": ",".join(map(str, pedidos))}).json()["tracks"]
        assert [t["id"] for t in temas] == [ids[9], ids[500], ids[3]]
        assert temas[0] == c.get(f"/api/tracks/{ids[9]}").json()
        for malo in ("", "1,", "1;2", "a", "-1", "9" * 19, ",".join(map(str, ids[:101]))):
            assert c.get("/api/tracks/lote", params={"ids": malo}).status_code in (400, 422), malo


@pytest.mark.parametrize("ruta", ["ids", "lote?ids=1", "azar"])
def test_exigen_sesion(servidor, ruta):
    with servidor.cliente() as c:
        assert c.get(f"/api/tracks/{ruta}").status_code == 401


def test_azar(tmp_path):
    s = Servidor(tmp_path)
    s.arrancar()
    try:
        with s.entrar() as c:
            s.sql("DELETE FROM tracks")
            assert c.get("/api/tracks/azar").status_code == 204          # biblioteca vacía
            ids = s.temas(12)
            assert c.get("/api/tracks/azar").status_code == 204          # nada en su lugar
            for n in ids[:4]:
                (s.media / "audio").mkdir(parents=True, exist_ok=True)
                (s.media / "audio" / f"{n}.m4a").write_bytes(b"x")
                s.sql("UPDATE tracks SET audio_path = ? WHERE id = ?", (f"audio/{n}.m4a", n))
            s.sql("DELETE FROM tracks WHERE id IN (?,?,?,?,?)", tuple(ids[7:]))
            s.sql("UPDATE tracks SET video_path = 'video/falta.mp4' WHERE id = ?", (ids[0],))
            s.sql("INSERT INTO genres (name) VALUES ('Audiolibros')")
            s.sql("UPDATE tracks SET genre_id = (SELECT id FROM genres WHERE name = 'Audiolibros') WHERE id = ?", (ids[1],))
            vistos = [c.get("/api/tracks/azar").json() for _ in range(40)]
            assert {t["id"] for t in vistos} == {ids[2], ids[3]}         # ni el incompleto ni el audiolibro
            assert vistos[0] == c.get(f"/api/tracks/{vistos[0]['id']}").json()
            assert s.sql("SELECT COUNT(*) FROM play_events") == [(0,)]
    finally:
        s.parar()
