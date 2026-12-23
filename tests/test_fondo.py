"""Audio para la pantalla apagada: GET /api/stream/{id}/fondo."""
import json
import subprocess
import time

import pytest


def _video(ruta, segundos=6, retraso=0, codec="aac"):
    """Video con un tono cuya pista de audio empieza `retraso` segundos después."""
    ruta.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc=s=160x90:r=10:d={segundos}",
                    "-itsoffset", str(retraso), "-f", "lavfi", "-i", f"sine=440:d={segundos - retraso}",
                    "-map", "0:v", "-map", "1:a", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", codec,
                    str(ruta)], check=True)


def _tema(srv, archivo, extraido=0, crear=True, **kw):
    tid = srv.temas(1)[0]
    if crear:
        _video(srv.media / "video" / archivo, **kw)
    srv.sql("UPDATE tracks SET video_path = ?, audio_path = ?, audio_extracted = ? WHERE id = ?",
            (f"video/{archivo}", f"audio/{archivo}.m4a", extraido, tid))
    return tid


def _esperar(c, tid, limite=30, **kw):
    fin = time.monotonic() + limite
    while time.monotonic() < fin:
        r = c.get(f"/api/stream/{tid}/fondo", **kw)
        if r.status_code != 202:
            return r
        assert r.headers["retry-after"] and r.headers["cache-control"] == "no-store" and not r.content
        time.sleep(0.1)
    raise AssertionError("la pista no terminó")


def _pistas(ruta):
    salida = subprocess.run(["ffprobe", "-v", "error", "-print_format", "json", "-show_streams", "-show_format",
                             str(ruta)], check=True, capture_output=True).stdout
    return json.loads(salida)


def _inicio_del_sonido(ruta):
    pcm = subprocess.run(["ffmpeg", "-v", "error", "-i", str(ruta), "-f", "s8", "-ac", "1", "-ar", "8000", "-"],
                         check=True, capture_output=True).stdout
    return next(i for i, b in enumerate(pcm) if 4 < b < 252) / 8000


@pytest.fixture(scope="module")
def admin(servidor):
    with servidor.entrar() as c:
        yield c


def test_exige_sesion_y_tema(servidor, admin):
    tid = _tema(servidor, "sesion.mp4", crear=False)
    with servidor.cliente() as anonimo:
        assert anonimo.get(f"/api/stream/{tid}/fondo").status_code == 401
    assert admin.get("/api/stream/999999/fondo").status_code == 404
    assert admin.get(f"/api/download/{tid}/fondo").status_code == 400


@pytest.mark.parametrize("codec", ["aac", "libopus"])
def test_audio_aparte_entrega_la_pista_del_video(servidor, admin, tmp_path, codec):
    tid = _tema(servidor, f"aparte-{codec}.mp4", retraso=1, codec=codec)
    r = _esperar(admin, tid)
    assert r.status_code == 200 and r.headers["content-type"] == "audio/mp4"
    (tmp_path / "f.m4a").write_bytes(r.content)
    info = _pistas(tmp_path / "f.m4a")
    assert [s["codec_type"] for s in info["streams"]] == ["audio"]  # con imagen, Android la pausaría
    assert info["streams"][0]["codec_name"] == "aac"  # el Opus en MP4 no suena en todos los iPhone
    # Misma línea de tiempo que el video: el segundo de retraso se conserva como silencio
    assert abs(float(info["streams"][0]["start_time"])) < 0.05
    assert abs(float(info["format"]["duration"]) - 6) < 0.2
    assert abs(_inicio_del_sonido(tmp_path / "f.m4a") - 1) < 0.1
    parcial = admin.get(f"/api/stream/{tid}/fondo", headers={"Range": "bytes=0-99"})
    assert parcial.status_code == 206 and parcial.content == r.content[:100]


def test_audio_extraido_se_usa_tal_cual(servidor, admin):
    tid = _tema(servidor, "extraido.mp4", extraido=1, crear=False)
    (servidor.media / "audio").mkdir(exist_ok=True)
    (servidor.media / "audio/extraido.mp4.m4a").write_bytes(b"audio extraido")
    assert admin.get(f"/api/stream/{tid}/fondo").content == b"audio extraido"
    assert "extraido.mp4" not in "".join(x for x in servidor.registro.read_text().splitlines() if "fondo lista" in x)


def test_una_sola_copia_y_fallos_sin_insistir(servidor, admin):
    tid = _tema(servidor, "una.mp4")
    for _ in range(10):
        admin.get(f"/api/stream/{tid}/fondo")
    assert _esperar(admin, tid).status_code == 200
    assert sum("fondo lista" in x and "una.mp4" in x for x in servidor.registro.read_text().splitlines()) == 1
    assert _esperar(admin, _tema(servidor, "ausente.mp4", crear=False)).status_code == 404
    danado = _tema(servidor, "danado.mp4", crear=False)
    (servidor.media / "video/danado.mp4").write_bytes(b"esto no es video" * 100)
    assert _esperar(admin, danado).status_code == 404
    assert admin.get(f"/api/stream/{danado}/fondo").status_code == 404
    assert servidor.registro.read_text().count("No se pudo separar el audio de video/danado.mp4") == 1
    assert not list((servidor.db.parent / "fondo").glob("*.parcial"))


def test_la_cache_respeta_el_tope(otro_servidor):
    srv = otro_servidor(MITUBE_FONDO_MAX_MB="0").arrancar()
    with srv.entrar() as c:
        tid = _tema(srv, "tope.mp4")
        c.get(f"/api/stream/{tid}/fondo")
        fin = time.monotonic() + 20
        while "fondo lista" not in srv.registro.read_text() and time.monotonic() < fin:
            time.sleep(0.1)
        assert not list((srv.db.parent / "fondo").glob("*.m4a"))


def test_la_api_indica_el_origen_del_audio(servidor, admin):
    for extraido in (0, 1):
        tid = _tema(servidor, f"origen{extraido}.mp4", extraido=extraido, crear=False)
        assert admin.get(f"/api/tracks/{tid}").json()["audio_extracted"] is bool(extraido)
