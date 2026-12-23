"""Problemas vistos en una instalación real con los medios en un NAS por CIFS:
archivos "stale", almacenamiento lento, archivos ausentes y restos al borrar."""
import errno
import threading
import time
from pathlib import Path

import httpx
import pytest
from test_medios import archivos, subir, tono

# Se carga al arrancar el servidor (sitecustomize) para simular el NAS
SABOTAJE = '''
import errno, os, pathlib, shutil, tempfile, time
modo = os.environ.get("SABOTAJE")
if modo == "lento":
    copiar, escribir = shutil.copyfileobj, tempfile.SpooledTemporaryFile.write
    def copyfileobj(*a):
        time.sleep(1.5)
        return copiar(*a)
    def write(self, datos):
        if self._rolled:
            time.sleep(0.02)
        return escribir(self, datos)
    shutil.copyfileobj, tempfile.SpooledTemporaryFile.write = copyfileobj, write
elif modo == "recepcion":
    def write(self, datos):
        raise OSError(errno.ESTALE, "Stale file handle")
    tempfile.SpooledTemporaryFile.write = write
elif modo == "lectura":
    original = pathlib.Path.is_file
    def is_file(self, *a, **k):
        if "media" in self.parts and "audio" in self.parts:
            raise OSError(errno.ESTALE, "Stale file handle")
        return original(self, *a, **k)
    pathlib.Path.is_file = is_file
'''


def programa(carpeta: Path, nombre: str, guion: str) -> None:
    carpeta.mkdir(exist_ok=True)
    p = carpeta / nombre
    p.write_text("#!/bin/sh\n" + guion)
    p.chmod(0o755)


@pytest.fixture
def nas(otro_servidor, tmp_path):
    """Servidor con el almacenamiento saboteado o con ffprobe/ffmpeg sustituidos."""
    def crear(modo="", **guiones):
        import os
        (tmp_path / "py").mkdir()
        (tmp_path / "py" / "sitecustomize.py").write_text(SABOTAJE)
        for nombre, guion in guiones.items():
            programa(tmp_path / "bin", nombre, guion)
        return otro_servidor(SABOTAJE=modo, PYTHONPATH=str(tmp_path / "py"),
                             PATH=f"{tmp_path / 'bin'}:{os.environ['PATH']}").arrancar()
    return crear


def real(nombre):
    import shutil
    return shutil.which(nombre)


# ---------- ESTALE ----------

def test_estale_pasajero_se_reintenta(nas, tmp_path):
    marca = tmp_path / "ya"
    s = nas(ffprobe=f'[ -e {marca} ] && exec {real("ffprobe")} "$@"\n'
                    f'touch {marca}; echo "x.mp3: Stale file handle" >&2; exit 1\n')
    with s.entrar() as a:
        assert subir(a, tono(tmp_path / "a.mp3", 500), "Reintento").status_code == 201
    assert marca.exists()


@pytest.mark.parametrize("modo", ["ffprobe", "recepcion"])
def test_estale_persistente_no_culpa_al_archivo(nas, tmp_path, modo):
    s = nas(modo, **({"ffprobe": 'echo "Stale file handle" >&2; exit 1\n'} if modo == "ffprobe" else {}))
    ruta = tono(tmp_path / "a.mp3", 501, "-b:a", "320k")
    if modo == "recepcion":  # solo se escribe a disco si el archivo pasa de 1 MB
        ruta.write_bytes(ruta.read_bytes() * 12)
    with s.entrar() as a:
        r = subir(a, ruta, "Falla")
        assert r.status_code == 503 and "almacenamiento" in r.json()["detail"], r.text
        assert "retry-after" in r.headers
        assert a.get("/api/tracks").json()["total"] == 0
    assert not archivos(s) and not list(s.tmpdir.iterdir())


def test_guardar_y_leer_reintentan(tmp_path, monkeypatch):
    from server import media_processing as mp
    monkeypatch.setattr(mp, "AUDIO_DIR", tmp_path)
    monkeypatch.setattr(mp.time, "sleep", lambda s: None)
    origen = tmp_path / "x.mp3"
    origen.write_bytes(b"datos")
    original, fallos = Path.replace, []

    def replace(self, a):
        if len(fallos) < 2:
            fallos.append(1)
            raise OSError(errno.ESTALE, "Stale file handle")
        return original(self, a)

    monkeypatch.setattr(Path, "replace", replace)
    assert mp.store_upload(origen, ".mp3", "audio").read_bytes() == b"datos"

    def siempre():
        fallos.append(1)
        raise OSError(errno.ESTALE, "Stale file handle")

    fallos.clear()
    with pytest.raises(OSError):
        mp.reintentar(siempre)
    assert len(fallos) == 4


def test_importador_sigue_tras_un_error_de_almacenamiento(nas, tmp_path):
    s = nas(ffprobe=f'case "$*" in *malo.mp3*) echo "Stale file handle" >&2; exit 1;; esac\n'
                    f'exec {real("ffprobe")} "$@"\n')
    carpeta = tmp_path / "musica"
    carpeta.mkdir()
    tono(carpeta / "malo.mp3", 502)
    tono(carpeta / "sano.mp3", 503)
    r = s.python("import_media.py", str(carpeta))
    assert r.returncode == 0, r.stderr
    assert "malo.mp3: error de almacenamiento" in r.stdout and "sano.mp3: creado" in r.stdout


# ---------- Respuesta fluida ----------

def test_fluido_con_almacenamiento_y_ffprobe_lentos(nas, tmp_path):
    """Recepción, copia y ffprobe lentos: nada de eso debe detener a los demás usuarios."""
    s = nas("lento", ffprobe=f'sleep 2; exec {real("ffprobe")} "$@"\n')
    ruta = tono(tmp_path / "a.mp3", 504, "-b:a", "320k")
    ruta.write_bytes(ruta.read_bytes() * 60)
    with s.entrar() as a, s.cliente() as c:
        previo = subir(a, tono(tmp_path / "b.mp3", 505), "Previo").json()["id"]
        estados, fin = [], threading.Event()

        def trabajo():
            with httpx.Client(base_url=s.url, timeout=60, headers=a.headers) as otro:
                estados.append(subir(otro, ruta, "Lento").status_code)
            fin.set()

        inicio = time.perf_counter()
        threading.Thread(target=trabajo).start()
        peor, n = 0.0, 0
        while not fin.is_set():
            for pedir in (lambda: c.get("/api/auth/config"), lambda: a.get("/api/tracks"),
                          lambda: a.get(f"/api/stream/{previo}/audio", headers={"Range": "bytes=0-999"})):
                t = time.perf_counter()
                assert pedir().status_code in (200, 206)
                peor, n = max(peor, time.perf_counter() - t), n + 1
            time.sleep(0.02)
    assert estados == [201] and time.perf_counter() - inicio > 3.5
    assert n > 60 and peor < 0.5, (n, peor)


# ---------- Archivos ausentes ----------

def test_archivo_ausente_responde_404(servidor):
    tid = servidor.temas(1, "Ausente")[0]
    servidor.sql("UPDATE tracks SET video_path = 'video/no.mp4', cover_path = 'covers/no.jpg' WHERE id = ?", (tid,))
    with servidor.entrar() as c:
        for ruta in (f"stream/{tid}/audio", f"stream/{tid}/video", f"download/{tid}/audio", f"cover/{tid}"):
            for cab in ({}, {"Range": "bytes=0-0"}):
                r = c.get(f"/api/{ruta}", headers=cab)
                assert r.status_code == 404 and r.json()["detail"], ruta
        lista = c.post("/api/playlists", json={"name": "Con ausentes"}).json()["id"]
        assert c.post(f"/api/playlists/{lista}/tracks", json={"track_ids": [tid]}).status_code in (200, 201)
        assert [t["id"] for t in c.get(f"/api/playlists/{lista}").json()["tracks"]] == [tid]


def test_almacenamiento_caido_no_es_404(nas):
    s = nas("lectura")
    tid = s.temas(1)[0]
    with s.entrar() as c:
        r = c.get(f"/api/stream/{tid}/audio")
    assert r.status_code == 503 and "almacenamiento" in r.json()["detail"]


# ---------- Huérfanos ----------

def test_borrar_el_ultimo_tema_limpia_artista_y_album(servidor):
    def existe(tabla, i):
        return bool(servidor.sql(f"SELECT 1 FROM {tabla} WHERE id = ?", (i,)))

    a, b = (servidor.sql("INSERT INTO artists (name) VALUES (?) RETURNING id", (n,))[0][0] for n in ("Solo", "Ajeno"))
    disco, recopilacion = (servidor.sql("INSERT INTO albums (title, artist_id) VALUES (?,?) RETURNING id", x)[0][0]
                           for x in (("Disco", a), ("Recopilación", b)))
    t1, t2, t3 = servidor.temas(3, "Huérfano")
    servidor.sql("UPDATE tracks SET artist_id = ?, album_id = ? WHERE id IN (?,?)", (a, disco, t1, t2))
    servidor.sql("UPDATE tracks SET artist_id = ?, album_id = ? WHERE id = ?", (a, recopilacion, t3))
    with servidor.entrar() as c:
        def borrar(t):
            assert c.delete(f"/api/admin/tracks/{t}").status_code == 200

        borrar(t1)
        assert existe("albums", disco) and existe("artists", a)
        borrar(t2)
        assert not existe("albums", disco) and existe("artists", a)  # le queda un tema en otro álbum
        borrar(t3)
        assert not existe("artists", a) and not existe("albums", recopilacion)
        assert existe("artists", b)  # no era el artista del tema borrado
        assert c.delete(f"/api/admin/tracks/{t3}").status_code == 404


def test_subida_sobrevive_si_se_borra_su_artista_mientras_tanto(nas, tmp_path):
    """El artista existe al empezar y se queda sin temas mientras se procesa el video."""
    aviso = tmp_path / "ffmpeg-en-marcha"
    s = nas(ffmpeg=f'touch {aviso}; sleep 1; exec {real("ffmpeg")} "$@"\n')
    from conftest import ffmpeg
    video = tmp_path / "v.mp4"
    ffmpeg("-f", "lavfi", "-i", "testsrc=d=2:s=160x120:r=5", "-f", "lavfi", "-i", "sine=506:d=2",
           "-c:v", "libx264", "-c:a", "aac", "-shortest", video)
    with s.entrar() as a, s.entrar() as b:
        previo = subir(a, tono(tmp_path / "a.mp3", 507), "Primero", "Fugaz").json()["id"]
        r = []
        h = threading.Thread(target=lambda: r.append(subir(a, video, "Segundo", "Fugaz")))
        h.start()
        while not aviso.exists():
            time.sleep(0.02)
        assert b.delete(f"/api/admin/tracks/{previo}").status_code == 200
        h.join()
        assert r[0].status_code == 201, r[0].text
        assert b.get(f"/api/tracks/{r[0].json()['id']}").json()["artist"] == "Fugaz"
