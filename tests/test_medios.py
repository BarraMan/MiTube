"""Subidas, límites de FFmpeg, búsqueda y duplicados."""
import errno
import os
import sqlite3
import threading
import time
from pathlib import Path

import httpx
import pytest
from conftest import ffmpeg

BUSCADOS = [("Canción de Ñandú", "José Ágil"), ("MÚSICA LIGERA", "Soda Estéreo"), ("Straße", "Björk")]


@pytest.fixture(scope="module")
def admin(servidor):
    return servidor.entrar()


def archivos(s):
    return {str(f.relative_to(s.media)) for f in s.media.rglob("*") if f.is_file()}


def subir(c, ruta: Path, titulo, artista="Medios", cover=None):
    f = {"media": (ruta.name, ruta.read_bytes())}
    if cover:
        f["cover"] = (cover.name, cover.read_bytes())
    return c.post("/api/admin/tracks", files=f, data={"title": titulo, "artist": artista})


def tono(ruta: Path, hz: int, *extra) -> Path:
    ffmpeg("-f", "lavfi", "-i", f"sine={hz}:d=3", *extra, ruta)
    return ruta


# ---------- Almacenamiento ----------

def test_subida_entre_sistemas_de_archivos(servidor, admin, tmp_path):
    if servidor.tmpdir.stat().st_dev == servidor.media.stat().st_dev:
        pytest.skip("no hay un segundo sistema de archivos")
    r = subir(admin, tono(tmp_path / "a.mp3", 441), "Cruce")
    assert r.status_code == 201, r.text
    tid = r.json()["id"]
    assert admin.get(f"/api/stream/{tid}/audio").content == (tmp_path / "a.mp3").read_bytes()
    assert not [a for a in archivos(servidor) if ".subida-" in a]
    assert not list(servidor.tmpdir.iterdir())


def test_subida_en_el_mismo_sistema_de_archivos(otro_servidor, tmp_path):
    s = otro_servidor().arrancar()
    with s.entrar() as a:
        assert subir(a, tono(tmp_path / "a.mp3", 442), "Local").status_code == 201
    assert not list(s.tmpdir.iterdir())


@pytest.mark.parametrize("fallo", ["copia", "tamano", "renombrar"])
def test_fallo_al_guardar_no_deja_restos(tmp_path, monkeypatch, fallo):
    from server import media_processing as mp
    destino = tmp_path / "audio"
    destino.mkdir()
    origen = tmp_path / "x.mp3"
    origen.write_bytes(b"datos" * 1000)
    monkeypatch.setattr(mp, "AUDIO_DIR", destino)
    original = Path.replace

    def replace(self, a):
        if self == origen:
            raise OSError(errno.EXDEV, "otro dispositivo")
        if fallo == "renombrar":
            raise OSError(errno.EIO, "falla")
        return original(self, a)

    def copia(o, d, n):
        d.write(b"da")
        if fallo == "copia":
            raise OSError(errno.ENOSPC, "sin espacio")

    monkeypatch.setattr(Path, "replace", replace)
    if fallo != "renombrar":
        monkeypatch.setattr(mp.shutil, "copyfileobj", copia)
    with pytest.raises(OSError):
        mp.store_upload(origen, ".mp3", "audio")
    assert os.listdir(destino) == [] and origen.exists()


def test_archivo_invalido_no_deja_restos(servidor, admin, tmp_path):
    antes = archivos(servidor)
    malo = tmp_path / "malo.mp3"
    malo.write_bytes(b"ID3" + os.urandom(5000))
    assert subir(admin, malo, "Roto").status_code == 400
    bueno = tono(tmp_path / "b.mp3", 443)
    portada = tmp_path / "p.jpg"
    portada.write_bytes(b"no es imagen, ni de lejos")
    assert subir(admin, bueno, "Portada mala", cover=portada).status_code == 400
    assert archivos(servidor) == antes and not list(servidor.tmpdir.iterdir())


def test_responde_durante_una_subida(servidor, admin, tmp_path):
    video = tmp_path / "largo.mp4"
    ffmpeg("-f", "lavfi", "-i", "testsrc=d=900:s=320x240:r=5", "-f", "lavfi", "-i", "anoisesrc=d=900",
           "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", "-shortest", video)
    fin, estado = threading.Event(), []

    def trabajo():
        estado.append(subir(admin, video, "Largo").status_code)
        fin.set()

    threading.Thread(target=trabajo).start()
    peores, n = 0.0, 0
    with httpx.Client(base_url=servidor.url) as c:
        while not fin.is_set():
            t = time.perf_counter()
            assert c.get("/api/health").status_code == 200
            peores, n = max(peores, time.perf_counter() - t), n + 1
            time.sleep(0.02)
    assert estado == [201] and n > 20 and peores < 0.5, (estado, n, peores)


def test_dos_subidas_simultaneas_del_mismo_tema(servidor, tmp_path):
    rutas = [tono(tmp_path / "1.mp3", 450), tono(tmp_path / "2.mp3", 451)]
    estados = []

    def una(ruta):
        with servidor.entrar() as c:
            estados.append(subir(c, ruta, "Gemelo").status_code)

    hilos = [threading.Thread(target=una, args=(r,)) for r in rutas]
    [h.start() for h in hilos]
    [h.join() for h in hilos]
    assert sorted(estados) == [201, 409]
    assert servidor.sql("SELECT COUNT(*) FROM tracks WHERE title = 'Gemelo'") == [(1,)]


# ---------- FFmpeg ----------

def test_ffprobe_no_abre_archivos_que_solo_apuntan_a_otros(tmp_path):
    """Una lista (concat, HLS...) haría que FFmpeg leyera otras rutas del servidor."""
    from server.media_processing import ffprobe_info
    otro = tono(tmp_path / "otro.mp3", 600)
    lista = tmp_path / "lista.mp3"
    lista.write_text("ffconcat version 1.0\nfile otro.mp3\n")
    assert ffprobe_info(otro) is not None
    assert ffprobe_info(lista) is None


def test_formatos_reales(servidor, admin, tmp_path):
    imagen = tmp_path / "p.jpg"
    ffmpeg("-f", "lavfi", "-i", "testsrc=s=600x600", "-frames:v", "1", imagen)
    base = tono(tmp_path / "base.mp3", 700)
    con_portada = tmp_path / "portada.mp3"
    ffmpeg("-i", base, "-i", imagen, "-map", "0", "-map", "1", "-c", "copy",
           "-disposition:v", "attached_pic", con_portada)
    grande = tmp_path / "4k.mp4"
    ffmpeg("-f", "lavfi", "-i", "testsrc2=d=2:s=3840x2160:r=30", "-f", "lavfi", "-i", "sine=710:d=2",
           "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", grande)
    casos = [con_portada, grande, tono(tmp_path / "f.flac", 720), tono(tmp_path / "g.m4a", 730)]
    for ruta in casos:
        r = subir(admin, ruta, ruta.name, cover=imagen if ruta.suffix == ".flac" else None)
        assert r.status_code == 201, (ruta.name, r.text)
        tema = admin.get("/api/tracks", params={"q": ruta.name}).json()["tracks"][0]
        assert tema["has_video"] is (ruta.suffix == ".mp4")
        if ruta.suffix in (".mp4", ".flac"):
            assert admin.get(f"/api/cover/{r.json()['id']}").content[:3] == b"\xff\xd8\xff"


# ---------- Búsqueda y duplicados ----------

@pytest.fixture(scope="module")
def biblioteca(tmp_path_factory):
    """26,000 temas, como una biblioteca real."""
    from conftest import Servidor
    s = Servidor(tmp_path_factory.mktemp("grande"))
    assert s.python("seed.py").returncode == 0
    con = sqlite3.connect(s.db)
    con.executemany("INSERT INTO artists (id, name) VALUES (?,?)", [(i, f"Artista Número {i}") for i in range(1, 7001)])
    con.executemany("INSERT INTO albums (id, title, artist_id) VALUES (?,?,?)",
                    [(i, f"Álbum {i}", i % 7000 + 1) for i in range(1, 8001)])
    con.executemany("INSERT INTO tracks (title, artist_id, album_id, audio_path) VALUES (?,?,?,'audio/x.m4a')",
                    [(f"Canción común {i}", i % 7000 + 1, i % 8000 + 1) for i in range(26_000)])
    for i, (titulo, artista) in enumerate(BUSCADOS):
        con.execute("INSERT INTO artists (id, name) VALUES (?,?)", (9000 + i, artista))
        con.execute("INSERT INTO tracks (title, artist_id, audio_path) VALUES (?,?,'audio/x.m4a')", (titulo, 9000 + i))
    con.commit()
    con.close()
    yield s.arrancar()
    s.parar()


@pytest.mark.parametrize("texto,titulo", [
    ("nandu", "Canción de Ñandú"), ("ÑANDÚ", "Canción de Ñandú"), ("jose agil", None), ("AGIL", "Canción de Ñandú"),
    ("musica ligera", "MÚSICA LIGERA"), ("estereo", "MÚSICA LIGERA"), ("bjork", "Straße"), ("strasse", "Straße"),
])
def test_busqueda_sin_acentos(biblioteca, texto, titulo):
    with biblioteca.entrar() as c:
        titulos = [t["title"] for t in c.get("/api/tracks", params={"q": texto}).json()["tracks"]]
    assert titulos == [titulo or "Canción de Ñandú"]


def test_busqueda_rapida(biblioteca):
    with biblioteca.entrar() as c:
        c.get("/api/tracks", params={"q": "calentar"})
        t = time.perf_counter()
        for texto in ("comun 259", "numero 41", "no existe nada asi", "a"):
            assert c.get("/api/tracks", params={"q": texto}).status_code == 200
        medio = (time.perf_counter() - t) / 4
    assert medio < 0.5, medio


def test_duplicados_ignoran_mayusculas_pero_no_acentos(servidor, admin, tmp_path):
    def nuevo(hz, titulo, artista):
        return subir(admin, tono(tmp_path / f"{hz}.mp3", hz), titulo, artista).status_code

    assert nuevo(800, "ÁRBOL", "Ñu") == 201
    assert nuevo(801, "árbol", "ñu") == 409
    assert nuevo(802, "arbol", "Ñu") == 201
    assert nuevo(803, "Árbol", "Nu") == 201
    assert servidor.sql("SELECT COUNT(*) FROM artists WHERE name IN ('Ñu', 'ñu')") == [(1,)]
