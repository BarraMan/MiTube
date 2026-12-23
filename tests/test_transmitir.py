"""Transmisión al televisor: enlaces firmados (/api/tv) y copias compatibles (server/copias.py)."""
import base64
import hashlib
import hmac
import json
import re
import shutil
import subprocess
import time

import pytest
from conftest import CLAVE, ffmpeg

H264 = ("-c:v", "libx264", "-pix_fmt", "yuv420p", "-profile:v", "high", "-level:v", "3.0")


def _medio(ruta, *formato, segundos=4, tamano="160x90", fps=10, canales=1):
    ruta.parent.mkdir(parents=True, exist_ok=True)
    video = ["-f", "lavfi", "-i", f"testsrc=s={tamano}:r={fps}:d={segundos}"] if ruta.suffix == ".mp4" else []
    ffmpeg(*video, "-f", "lavfi", "-i", f"sine=440:d={segundos}", "-ac", canales, *formato, ruta)


def _tema(srv, nombre, *formato, audio=None, portada=False, **kw):
    """Tema cuyo video (o audio, si `nombre` no es .mp4) tiene ese formato."""
    tid = srv.temas(1, nombre)[0]
    es_video = nombre.endswith(".mp4")
    _medio(srv.media / ("video" if es_video else "audio") / nombre, *formato, **kw)
    if es_video:
        srv.sql("UPDATE tracks SET video_path = ?, audio_path = ? WHERE id = ?",
                (f"video/{nombre}", audio or "audio/no-esta.m4a", tid))
    else:
        srv.sql("UPDATE tracks SET audio_path = ? WHERE id = ?", (f"audio/{nombre}", tid))
    if portada:
        ffmpeg("-f", "lavfi", "-i", "testsrc=s=64x64:d=1", "-frames:v", 1, srv.media / "covers" / f"{nombre}.jpg")
        srv.sql("UPDATE tracks SET cover_path = ? WHERE id = ?", (f"covers/{nombre}.jpg", tid))
    return tid


def _pedir(c, *ids, modo="video"):
    r = c.post("/api/tv/enlaces", json={"track_ids": ids, "modo": modo}, headers={"X-Requested-With": "MiTube"})
    assert r.status_code == 200, r.text
    return r.json()["temas"]


def _listo(c, *ids, modo="video", limite=90):
    fin = time.monotonic() + limite
    while time.monotonic() < fin:
        temas = _pedir(c, *ids, modo=modo)
        if temas[0]["estado"] not in ("en_espera", "preparando"):
            return temas[0]
        time.sleep(0.1)
    raise AssertionError("la copia no terminó")


def _pistas(datos_o_ruta):
    salida = subprocess.run(["ffprobe", "-v", "error", "-print_format", "json", "-show_streams", "-show_format",
                             str(datos_o_ruta)], check=True, capture_output=True).stdout
    return json.loads(salida)


def _b64(datos):
    return base64.urlsafe_b64encode(datos).rstrip(b"=").decode()


def _firmado(srv, contenido):
    """Un enlace con la clave real del servidor y el contenido que se quiera."""
    clave = bytes.fromhex(srv.sql("SELECT value FROM settings WHERE key = 'clave_enlaces'")[0][0])
    datos = _b64(contenido.encode())
    return f"/api/tv/{datos}.{_b64(hmac.new(clave, b'mitube-tv:' + datos.encode(), hashlib.sha256).digest())}/tema.mp4"


@pytest.fixture(scope="module")
def srv(tmp_path_factory):
    from conftest import Servidor
    base = tmp_path_factory.mktemp("tv")
    s = Servidor(base, MITUBE_COPIAS=str(base / "copias"))
    try:
        yield s.arrancar()
    finally:
        s.parar()


@pytest.fixture(scope="module")
def admin(srv):
    with srv.entrar() as c:
        yield c


@pytest.fixture(scope="module")
def compatible(srv):
    return _tema(srv, "compatible.mp4", *H264, "-c:a", "aac", portada=True)


# ---------- Enlaces ----------

def test_enlace_sin_cookie_con_rango_y_cabeceras(srv, admin, compatible):
    t = _listo(admin, compatible)
    assert (t["estado"], t["tipo"], t["mime"]) == ("listo", "video", "video/mp4")
    original = (srv.media / "video" / "compatible.mp4").read_bytes()
    with srv.cliente() as tele:
        r = tele.get(t["url"])
        assert r.status_code == 200 and r.content == original and r.headers["content-type"] == "video/mp4"
        assert r.headers["access-control-allow-origin"] == "*" and r.headers["accept-ranges"] == "bytes"
        assert "private" in r.headers["cache-control"] and "set-cookie" not in r.headers
        r = tele.get(t["url"], headers={"Range": "bytes=10-19"})
        assert r.status_code == 206 and r.content == original[10:20]
        assert r.headers["content-range"] == f"bytes 10-19/{len(original)}"
        assert tele.get(t["url"], headers={"Range": "bytes=-5"}).content == original[-5:]
        assert tele.get(t["url"], headers={"Range": f"bytes={len(original)}-"}).status_code == 416
        r = tele.head(t["url"])
        assert r.status_code == 200 and not r.content and int(r.headers["content-length"]) == len(original)
        r = tele.head(t["url"], headers={"Range": "bytes=0-1"})
        assert r.status_code == 206 and r.headers["content-length"] == "2"
        for metodo in ("POST", "PUT", "DELETE", "PATCH", "OPTIONS"):
            assert tele.request(metodo, t["url"]).status_code == 405
        r = tele.get(t["caratula"])
        assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg"


def test_cors_solo_en_los_enlaces(srv, admin, compatible):
    for ruta in (f"/api/stream/{compatible}/video", f"/api/cover/{compatible}", "/api/tracks", "/"):
        r = admin.get(ruta, headers={"Origin": "https://otro.example"})
        assert r.status_code == 200 and "access-control-allow-origin" not in r.headers
    r = admin.post("/api/tv/enlaces", json={"track_ids": [compatible]}, headers={"Origin": "https://otro.example"})
    assert "access-control-allow-origin" not in r.headers


def test_pedir_enlaces_exige_sesion(srv, compatible):
    with srv.cliente() as anonimo:
        assert anonimo.post("/api/tv/enlaces", json={"track_ids": [compatible]}).status_code == 401
        r = anonimo.post("/api/auth/login", json={"username": "admin", "password": CLAVE})
        assert r.status_code == 200
        # Con cookie y sin la cabecera de la aplicación: otro sitio no puede pedirlos
        assert anonimo.post("/api/tv/enlaces", json={"track_ids": [compatible]}).status_code == 403


def test_firma_alterada(srv, admin, compatible):
    url = _listo(admin, compatible)["url"]
    firma = url.split("/")[3]
    datos, mac = firma.split(".")
    otra = "A" if mac[5] != "A" else "B"
    malos = [f"{datos}.{mac[:5]}{otra}{mac[6:]}", f"{datos}.{mac[:-1]}", f"{datos}.", datos, f".{mac}",
             f"{_b64(b'1:1:video:9999999999')}.{mac}", f"{datos}x.{mac}", "../../portal.db", "ñ.ñ", "a" * 5000]
    with srv.cliente() as tele:
        for m in malos:
            assert tele.get(f"/api/tv/{m}/tema.mp4").status_code in (403, 404), m
        assert tele.get(f"/api/tv/{firma}").status_code == 404


def test_de_otro_tema_u_otro_archivo(srv, admin, compatible):
    """Cambiar cualquier dato del enlace lo invalida: no sirve para otro tema ni para el audio."""
    url = _listo(admin, compatible)["url"]
    datos, mac = url.split("/")[3].split(".")
    texto = base64.urlsafe_b64decode(datos + "=" * (-len(datos) % 4)).decode()
    sesion, tid, variante, vence = texto.split(":")
    with srv.cliente() as tele:
        for cambio in (f"{sesion}:{int(tid) + 1}:{variante}:{vence}", f"{sesion}:{tid}:audio:{vence}",
                       f"{sesion}:{tid}:{variante}:{int(vence) + 1}", f"{int(sesion) + 1}:{tid}:{variante}:{vence}"):
            assert tele.get(f"/api/tv/{_b64(cambio.encode())}.{mac}/tema.mp4").status_code == 403
        # Con la firma correcta, lo que no existe tampoco se entrega
        assert tele.get(_firmado(srv, f"{sesion}:999999:video:{vence}")).status_code == 404
        assert tele.get(_firmado(srv, f"{sesion}:{tid}:otra:{vence}")).status_code == 403


def test_caducado(srv, admin, compatible):
    # La de `admin`: la más reciente puede ser de otra prueba y ya no valer
    datos = _listo(admin, compatible)["url"].split("/")[3].split(".")[0]
    sesion = base64.urlsafe_b64decode(datos + "=" * (-len(datos) % 4)).decode().split(":")[0]
    with srv.cliente() as tele:
        assert tele.get(_firmado(srv, f"{sesion}:{compatible}:video:{int(time.time()) + 60}")).status_code == 200
        assert tele.get(_firmado(srv, f"{sesion}:{compatible}:video:{int(time.time()) - 1}")).status_code == 403


def test_vigencia_alcanza_para_un_tema_largo(srv, admin, compatible):
    srv.sql("UPDATE tracks SET duration_seconds = 36000 WHERE id = ?", (compatible,))
    datos = _listo(admin, compatible)["url"].split("/")[3].split(".")[0]
    vence = int(base64.urlsafe_b64decode(datos + "=" * (-len(datos) % 4)).decode().split(":")[3])
    srv.sql("UPDATE tracks SET duration_seconds = 60 WHERE id = ?", (compatible,))
    assert 36000 + 5 * 3600 < vence - time.time() < 36000 + 7 * 3600


def test_no_vale_en_otra_ruta(srv, admin, compatible):
    firma = _listo(admin, compatible)["url"].split("/")[3]
    with srv.cliente() as tele:
        for ruta in ("/api/tracks", "/api/auth/me", f"/api/stream/{compatible}/video", f"/api/download/{compatible}/video",
                     f"/api/cover/{compatible}"):
            for kw in ({"headers": {"Authorization": f"Bearer {firma}"}}, {"params": {"token": firma}},
                       {"cookies": {"mitube_sesion": firma}}):
                assert tele.get(ruta, **kw).status_code == 401, ruta


def test_deja_de_valer_al_cerrar_la_sesion_o_desactivar_al_usuario(srv, admin, compatible):
    with srv.usuario("tele_uno") as c, srv.cliente() as tele:
        url = _listo(c, compatible)["url"]
        otra = _listo(admin, compatible)["url"]
        assert tele.get(url).status_code == 200
        assert c.post("/api/auth/logout").status_code == 200
        assert tele.get(url).status_code == 403
        assert tele.get(otra).status_code == 200  # los de otra sesión siguen
    with srv.usuario("tele_dos") as c, srv.cliente() as tele:
        url = _listo(c, compatible)["url"]
        srv.sql("UPDATE users SET is_active = 0 WHERE username = 'tele_dos'")
        assert tele.get(url).status_code == 403
        srv.sql("UPDATE users SET is_active = 1 WHERE username = 'tele_dos'")
        assert tele.get(url).status_code == 200
        srv.sql("UPDATE sessions SET expires_at = '2020-01-01 00:00:00' WHERE user_id = "
                "(SELECT id FROM users WHERE username = 'tele_dos')")
        assert tele.get(url).status_code == 403


def test_la_entrega_en_curso_se_corta(monkeypatch, tmp_path):
    from server.routers import stream
    archivo = tmp_path / "x"
    archivo.write_bytes(b"x" * stream.CHUNK * 3)
    monkeypatch.setattr(stream, "REVISION", -1)
    permisos = iter([True, False])
    partes = stream._file_iter(archivo, 0, stream.CHUNK * 3 - 1, lambda: next(permisos))
    assert len(next(partes)) == stream.CHUNK
    with pytest.raises(stream.ClientDisconnect):
        next(partes)


def test_no_quedan_en_los_registros(srv, admin, compatible):
    t = _listo(admin, compatible)
    with srv.cliente() as tele:
        tele.get(t["url"])
        tele.get(t["url"][:-20] + "/tema.mp4")
        tele.get(f"{t['caratula']}?x=1")
        # También si llegan donde no deben: incompletos, a otra ruta o como parámetro
        for url in (t["url"], t["caratula"]):
            firma = url.split("/")[3]
            datos, mac = firma.split(".")
            for ruta in (f"/api/tv/{firma}", f"/api/tv/{datos}/tema.mp4", f"/api/tv/{datos}./tema.mp4",
                         f"/api/tv/.{mac}/tema.mp4", f"/otra/{firma}/tema.mp4", f"/api/tracks?token={firma}",
                         f"/api/auth/me?a=1&token={datos}%2E{mac}&b=2"):
                assert tele.get(ruta).status_code in (401, 403, 404), ruta
    registro = srv.registro.read_text()
    assert "/api/tv/[enlace]/tema.mp4" in registro
    for url in (t["url"], t["caratula"]):
        for parte in url.split("/")[3].split("."):
            assert parte not in registro
    # Ni los de otras pruebas: dos enlaces solo son iguales si se piden en el mismo segundo
    assert not re.search(r"[\w-]+(\.|%2E)[\w-]{43}(?![\w-])", registro)
    assert '"POST /api/tv/enlaces HTTP' in registro  # lo demás se registra igual
    assert '"GET /api/auth/me?a=1&token=[enlace]&b=2 HTTP' in registro


def test_no_permite_listar(srv, admin):
    for ruta in ("/api/tv", "/api/tv/", "/api/tv/enlaces"):
        assert admin.get(ruta).status_code in (404, 405)
    assert _pedir(admin, 999999) == []
    r = admin.post("/api/tv/enlaces", json={"track_ids": list(range(1, 50))})
    assert r.status_code == 422


# ---------- Copias ----------

@pytest.mark.parametrize("nombre,formato,kw,imagen,sonido", [
    ("av1.mp4", ("-c:v", "libsvtav1", "-preset", "10", "-c:a", "aac"), {}, True, False),
    ("opus.mp4", (*H264, "-c:a", "libopus"), {}, False, True),
    ("diez-bits.mp4", ("-c:v", "libx264", "-pix_fmt", "yuv420p10le", "-c:a", "aac"), {}, True, False),
    ("nivel-51.mp4", ("-c:v", "libx264", "-pix_fmt", "yuv420p", "-level:v", "5.1", "-c:a", "aac"), {}, True, False),
    ("grande.mp4", ("-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac"),
     {"tamano": "2560x1440", "segundos": 1}, True, False),
    ("vertical.mp4", ("-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac"),
     {"tamano": "1080x1920", "segundos": 1}, True, False),
    ("envolvente.mp4", (*H264, "-c:a", "aac"), {"canales": 6}, False, True),
])
def test_convierte_solo_lo_necesario(srv, admin, nombre, formato, kw, imagen, sonido):
    tid = _tema(srv, nombre, *formato, **kw)
    origen = srv.media / "video" / nombre
    antes = (origen.stat().st_mtime_ns, origen.read_bytes())
    t = _listo(admin, tid)
    assert (t["estado"], t["tipo"], t["mime"]) == ("listo", "video", "video/mp4")
    assert (origen.stat().st_mtime_ns, origen.read_bytes()) == antes
    rel, = srv.sql("SELECT path FROM tv_copies WHERE track_id = ?", (tid,))[0]
    assert "/" not in rel  # relativa a la carpeta configurada
    copia = srv.base / "copias" / rel
    with srv.cliente() as tele:
        assert tele.get(t["url"]).content == copia.read_bytes()
        assert tele.get(t["url"], headers={"Range": "bytes=4-7"}).content == b"ftyp"
    info = _pistas(copia)
    v = next(s for s in info["streams"] if s["codec_type"] == "video")
    a = next(s for s in info["streams"] if s["codec_type"] == "audio")
    assert v["codec_name"] == "h264" and v["profile"] == "High" and v["level"] <= 41 and v["pix_fmt"] == "yuv420p"
    assert min(v["width"], v["height"]) <= 720
    assert (a["codec_name"], a["profile"]) == ("aac", "LC") and a["channels"] <= 2
    datos = copia.read_bytes()
    assert datos.index(b"moov") < datos.index(b"mdat")  # empieza sin leer el final
    original = _pistas(origen)
    vo = next(s for s in original["streams"] if s["codec_type"] == "video")
    assert abs(float(info["format"]["duration"]) - float(original["format"]["duration"])) < 0.3
    if not imagen:  # se copió tal cual
        assert v["nb_frames"] == vo["nb_frames"] and v.get("bit_rate") == vo.get("bit_rate")


@pytest.mark.parametrize("nombre,formato,estado,mime", [
    ("a.mp3", ("-c:a", "libmp3lame"), "original", "audio/mpeg"),
    ("a.flac", ("-c:a", "flac"), "original", "audio/flac"),
    ("a.m4a", ("-c:a", "aac"), "original", "audio/mp4"),
    ("alac.m4a", ("-c:a", "alac"), "copia", "audio/mp4"),
])
def test_audio(srv, admin, nombre, formato, estado, mime):
    tid = _tema(srv, nombre, *formato)
    t = _listo(admin, tid)
    assert (t["estado"], t["tipo"], t["mime"]) == ("listo", "audio", mime)
    assert srv.sql("SELECT status FROM tv_copies WHERE track_id = ?", (tid,)) == [(estado,)]
    with srv.cliente() as tele:
        assert tele.get(t["url"]).status_code == 200


def test_compatible_no_se_convierte(srv, admin, compatible):
    _listo(admin, compatible)
    assert srv.sql("SELECT status, path, bytes FROM tv_copies WHERE track_id = ? AND kind = 'video'",
                   (compatible,)) == [("original", None, 0)]


def test_modo_audio_de_un_video(srv, admin):
    _medio(srv.media / "audio" / "aparte.mp3", "-c:a", "libmp3lame")
    tid = _tema(srv, "con-audio.mp4", *H264, "-c:a", "aac", audio="audio/aparte.mp3")
    assert _listo(admin, tid, modo="audio")["mime"] == "audio/mpeg"


def test_video_danado_pasa_al_audio(srv, admin):
    _medio(srv.media / "audio" / "sano.mp3", "-c:a", "libmp3lame")
    tid = _tema(srv, "roto.mp4", *H264, "-c:a", "aac", audio="audio/sano.mp3")
    (srv.media / "video" / "roto.mp4").write_bytes(b"\0\0\0\x18ftypmp42" + b"\0" * 500)
    t = _listo(admin, tid)
    fin = time.monotonic() + 20
    while t["tipo"] == "video" and time.monotonic() < fin:
        t = _listo(admin, tid)
    assert (t["estado"], t["tipo"], t["motivo"], t["mime"]) == ("listo", "audio", "error", "audio/mpeg")


def test_original_reemplazado_se_vuelve_a_analizar(srv, admin):
    tid = _tema(srv, "antes.mp4", *H264, "-c:a", "libopus")
    _listo(admin, tid)
    vieja = srv.base / "copias" / srv.sql("SELECT path FROM tv_copies WHERE track_id = ?", (tid,))[0][0]
    assert vieja.exists()
    _medio(srv.media / "video" / "despues.mp4", *H264, "-c:a", "aac")
    srv.sql("UPDATE tracks SET video_path = 'video/despues.mp4' WHERE id = ?", (tid,))
    assert "copia" not in _listo(admin, tid)["url"]
    assert srv.sql("SELECT status FROM tv_copies WHERE track_id = ?", (tid,)) == [("original",)]
    assert not vieja.exists()


def test_copia_borrada_a_mano_se_repone(srv, admin):
    tid = _tema(srv, "repone.mp4", *H264, "-c:a", "libopus")
    url = _listo(admin, tid)["url"]
    (srv.base / "copias" / srv.sql("SELECT path FROM tv_copies WHERE track_id = ?", (tid,))[0][0]).unlink()
    with srv.cliente() as tele:
        assert tele.get(url).status_code == 404
        assert _listo(admin, tid)["estado"] == "listo"
        assert tele.get(url).status_code == 200


def test_borrar_el_tema_borra_su_copia(srv, admin):
    tid = _tema(srv, "adios.mp4", *H264, "-c:a", "libopus")
    url = _listo(admin, tid)["url"]
    copia = srv.base / "copias" / srv.sql("SELECT path FROM tv_copies WHERE track_id = ?", (tid,))[0][0]
    assert admin.delete(f"/api/admin/tracks/{tid}").status_code == 200
    assert not copia.exists() and srv.sql("SELECT 1 FROM tv_copies WHERE track_id = ?", (tid,)) == []
    with srv.cliente() as tele:
        assert tele.get(url).status_code == 404


def _convirtiendo(srv):
    salida = subprocess.run(["pgrep", "-af", str(srv.base / "copias")], capture_output=True, text=True).stdout
    return [x for x in salida.splitlines() if "ffmpeg" in x and "pgrep" not in x]


@pytest.fixture(scope="module")
def video_largo(tmp_path_factory):
    ruta = tmp_path_factory.mktemp("largo") / "largo.mp4"
    _medio(ruta, "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv444p", "-c:a", "aac",
           tamano="1920x1080", segundos=60, fps=30)
    return ruta


@pytest.fixture
def largos(srv, admin, video_largo):
    """Tres temas nuevos en cada prueba: una los borra y otra puede dejar lista su copia."""
    ids = srv.temas(3, "largo")
    for tid in ids:
        destino = srv.media / "video" / f"largo-{tid}.mp4"
        destino.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(video_largo, destino)
        srv.sql("UPDATE tracks SET video_path = ?, audio_path = 'audio/no-esta.m4a' WHERE id = ?",
                (f"video/{destino.name}", tid))
    yield ids
    _pedir(admin)  # nada queda convirtiéndose para la siguiente


def test_un_solo_trabajo_progreso_prioridad_y_cancelacion(srv, admin, largos):
    with srv.usuario("otra_tele") as otra:
        a, b, c = largos
        avances, maximo = set(), 0
        fin = time.monotonic() + 60
        while len(avances) < 3 and time.monotonic() < fin:
            t = _pedir(admin, a, b)
            avances.add(t[0]["progreso"])
            assert t[0]["estado"] in ("en_espera", "preparando") and t[1]["estado"] == "en_espera"
            maximo = max(maximo, len(_convirtiendo(srv)))
            time.sleep(0.2)
        assert len(avances) >= 3 and maximo == 1
        # Dos sesiones esperan el mismo tema: una sola conversión, y no se detiene si una se va
        _pedir(otra, a)
        _pedir(admin)
        time.sleep(0.6)
        assert len(_convirtiendo(srv)) == 1
        # Al irse la otra ya nadie la quiere
        _pedir(otra)
        fin = time.monotonic() + 10
        while _convirtiendo(srv) and time.monotonic() < fin:
            time.sleep(0.05)
        assert _convirtiendo(srv) == []
        # El archivo a medias se borra enseguida, pero después de que termina el proceso
        while list((srv.base / "copias").glob("*.parcial")) and time.monotonic() < fin:
            time.sleep(0.05)
        assert list((srv.base / "copias").glob("*.parcial")) == []
        assert srv.sql("SELECT 1 FROM tv_copies WHERE track_id = ?", (a,)) == []
        # Lo que se adelanta para después cede el turno a lo que alguien está esperando
        with_listo = _tema(srv, "ya.mp4", *H264, "-c:a", "aac")
        _listo(admin, with_listo)
        fin = time.monotonic() + 15
        while _pedir(admin, with_listo, b)[1]["estado"] != "preparando" and time.monotonic() < fin:
            time.sleep(0.1)
        fin = time.monotonic() + 15
        while _pedir(otra, c)[0]["estado"] != "preparando" and time.monotonic() < fin:
            time.sleep(0.1)
        assert _pedir(otra, c)[0]["estado"] == "preparando"
        assert _pedir(admin, with_listo, b)[1]["estado"] == "en_espera"
        _pedir(otra)
        _pedir(admin)


def test_el_tema_elegido_no_espera_al_anterior(srv, admin, largos):
    a, b, c = largos
    for elegido, anterior in ((b, a), (c, b)):
        fin = time.monotonic() + 15
        while _pedir(admin, anterior, elegido)[0]["estado"] != "preparando" and time.monotonic() < fin:
            time.sleep(0.05)
        # El anterior sigue en la cola, pero ya no es el que se espera
        fin = time.monotonic() + 5
        while (t := _pedir(admin, elegido, anterior))[0]["estado"] != "preparando" and time.monotonic() < fin:
            time.sleep(0.05)
        assert [x["estado"] for x in t] == ["preparando", "en_espera"]
    _pedir(admin)


def test_borrar_un_tema_mientras_se_convierte(srv, admin, largos):
    tid = largos[0]
    fin = time.monotonic() + 15
    while _pedir(admin, tid)[0]["estado"] != "preparando" and time.monotonic() < fin:
        time.sleep(0.05)
    assert admin.delete(f"/api/admin/tracks/{tid}").status_code == 200
    time.sleep(1)
    assert _convirtiendo(srv) == [] and list((srv.base / "copias").glob("*.parcial")) == []
    assert admin.get("/api/health").status_code == 200


# ---------- Carpeta, tope y preparación anticipada ----------

def test_tope_borra_las_menos_usadas(otro_servidor, tmp_path):
    s = otro_servidor(MITUBE_COPIAS=str(tmp_path / "c"), MITUBE_COPIAS_MAX_MB="3").arrancar()
    with s.entrar() as c:
        uno, dos, tres = (_tema(s, f"t{i}.mp4", *H264, "-c:a", "libopus", segundos=5) for i in range(3))
        assert _listo(c, uno)["estado"] == "listo"
        s.sql("UPDATE tv_copies SET bytes = 1500000")
        # Recién usada: no se borra para hacer lugar, se avisa que no cabe
        t = _listo(c, dos)
        fin = time.monotonic() + 10
        while t["motivo"] is None and time.monotonic() < fin:
            t = _pedir(c, dos)[0]
        assert t["motivo"] == "sin_espacio"
        s.sql("UPDATE tv_copies SET used_at = '2020-01-01 00:00:00'")
        assert _listo(c, tres)["estado"] == "listo"
        assert s.sql("SELECT track_id FROM tv_copies WHERE status = 'copia'") == [(tres,)]
        assert len(list((tmp_path / "c").iterdir())) == 1


def test_mover_la_carpeta_no_toca_la_bd(otro_servidor, tmp_path):
    s = otro_servidor(MITUBE_COPIAS=str(tmp_path / "vieja")).arrancar()
    with s.entrar() as c:
        tid = _tema(s, "muda.mp4", *H264, "-c:a", "libopus")
        _listo(c, tid)
        s.parar()
        (tmp_path / "vieja").rename(tmp_path / "nueva")
        s.env["MITUBE_COPIAS"] = str(tmp_path / "nueva")
        antes = s.sql("SELECT * FROM tv_copies")
        s.arrancar()
        c.base_url = s.url
        assert _pedir(c, tid)[0]["estado"] == "listo"
        assert s.sql("SELECT track_id, path FROM tv_copies") == [(f[0], f[4]) for f in antes]


def test_carpeta_inservible_no_impide_transmitir_originales(otro_servidor, tmp_path):
    """Sin volumen (sistema de solo lectura) o mal puesta dentro de los medios."""
    (tmp_path / "archivo").write_text("")
    s = otro_servidor(MITUBE_COPIAS=str(tmp_path / "archivo" / "x"))
    for carpeta in (s.env["MITUBE_COPIAS"], str(s.media / "video")):
        s.env["MITUBE_COPIAS"] = carpeta
        s.arrancar()
        with s.entrar() as c:
            bueno = _tema(s, "bueno.mp4", *H264, "-c:a", "aac")
            malo = _tema(s, "malo.mp4", *H264, "-c:a", "libopus")
            assert _listo(c, bueno)["estado"] == "listo"
            _listo(c, malo)
            fin = time.monotonic() + 10
            while (t := _pedir(c, malo)[0])["motivo"] is None and time.monotonic() < fin:
                time.sleep(0.05)
            assert t["motivo"] == "sin_espacio"
            assert (s.media / "video" / "malo.mp4").exists()
        s.parar()


def test_la_limpieza_solo_toca_lo_suyo(otro_servidor, tmp_path):
    c = tmp_path / "c"
    c.mkdir()
    suyos = [c / f"tv-{'a' * 32}.parcial", c / f"tv-{'b' * 32}.mp4"]
    ajenos = [c / "familia.mp4", c / f"{'c' * 32}.mp4", c / "tv-nota.txt"]
    for f in suyos + ajenos:
        f.write_text("x")
    s = otro_servidor(MITUBE_COPIAS=str(c)).arrancar()
    with s.entrar() as cli:
        _listo(cli, _tema(s, "x.mp4", *H264, "-c:a", "aac"))
    assert not any(f.exists() for f in suyos) and all(f.exists() for f in ajenos)


def test_precalentar_apagado_por_defecto_y_encendido(otro_servidor, tmp_path):
    for encendido in ("0", "1"):
        s = otro_servidor(MITUBE_COPIAS=str(tmp_path / f"c{encendido}"), MITUBE_COPIAS_PRECALENTAR=encendido)
        if encendido == "0":
            del s.env["MITUBE_COPIAS_PRECALENTAR"]
        s.arrancar()
        s.parar()
        tid = _tema(s, "p.mp4", *H264, "-c:a", "libopus")
        s.arrancar()
        # La conversión cede el procesador a todo lo demás: con la máquina ocupada tarda mucho más
        fin = time.monotonic() + (120 if encendido == "1" else 2)
        filas = []
        while len(filas) < 2 and time.monotonic() < fin:
            filas = s.sql("SELECT kind, status FROM tv_copies WHERE track_id = ? ORDER BY kind", (tid,))
            time.sleep(0.1)
        # El audio de este tema no existe: queda anotado y no se reintenta sin parar
        assert filas == ([("audio", "error"), ("video", "copia")] if encendido == "1" else [])
