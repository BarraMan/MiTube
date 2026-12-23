"""Envolvente rítmica de las animaciones: GET /api/tracks/{id}/ritmo."""
import os
import subprocess
import time

import httpx
import pytest

BANDAS, HZ = 7, 25


def _audio(ruta, segundos=8, grave=True):
    """Un golpe de 60 Hz (o de 5 kHz) cada medio segundo."""
    hz = 60 if grave else 5000
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                    f"aevalsrc='sin(2*PI*{hz}*t)*exp(-14*mod(t,0.5))*0.8':s=44100:d={segundos}",
                    "-c:a", "aac", str(ruta)], check=True)


def _tema(srv, archivo, segundos=8, **kw):
    tid = srv.temas(1)[0]
    rel = f"audio/{archivo}"
    (srv.media / "audio").mkdir(parents=True, exist_ok=True)
    if segundos:
        _audio(srv.media / rel, segundos, **kw)
    srv.sql("UPDATE tracks SET audio_path = ?, video_path = NULL WHERE id = ?", (rel, tid))
    return tid


def _esperar(c, tid, limite=30):
    fin = time.monotonic() + limite
    while time.monotonic() < fin:
        r = c.get(f"/api/tracks/{tid}/ritmo")
        if r.status_code != 202:
            return r
        assert r.headers["retry-after"]
        time.sleep(0.1)
    raise AssertionError("el ritmo no terminó")


def _calculos(srv, archivo):
    return sum("Ritmo calculado" in x and archivo in x for x in srv.registro.read_text().splitlines())


@pytest.fixture(scope="module")
def admin(servidor):
    with servidor.entrar() as c:
        yield c


def test_exige_sesion_y_tema(servidor, admin):
    tid = _tema(servidor, "sesion.m4a", 1)
    with servidor.cliente() as anonimo:
        assert anonimo.get(f"/api/tracks/{tid}/ritmo").status_code == 401
    assert admin.get("/api/tracks/999999/ritmo").status_code == 404


def test_formato_bandas_y_golpes(servidor, admin):
    tid = _tema(servidor, "grave.m4a")
    assert admin.get(f"/api/tracks/{tid}/ritmo").status_code == 202
    r = _esperar(admin, tid)
    assert r.status_code == 200 and r.headers["content-type"] == "application/octet-stream"
    d = r.content
    assert (d[0], d[1]) == (BANDAS, HZ) and (len(d) - 2) % BANDAS == 0
    assert abs((len(d) - 2) / BANDAS - 8 * HZ) <= 4
    muestras = [d[2 + i:2 + i + BANDAS] for i in range(0, len(d) - 2, BANDAS)]
    # El golpe grave domina y se ve: alto al inicio de cada medio segundo, bajo al final
    assert max(m[0] for m in muestras) > 200 and max(m[5] for m in muestras) < 120
    ciclo = [m[0] for m in muestras[50:150]]
    assert max(ciclo) > 3 * min(ciclo)

    agudo = _esperar(admin, _tema(servidor, "agudo.m4a", grave=False)).content
    assert max(agudo[2 + 6::BANDAS]) > 200 and max(agudo[2::BANDAS]) < 120


def test_no_repite_calculos_y_usa_la_cache(servidor, admin):
    tid = _tema(servidor, "cache.m4a", 20)
    for _ in range(12):
        admin.get(f"/api/tracks/{tid}/ritmo")
    primero = _esperar(admin, tid).content
    assert _esperar(admin, tid).content == primero
    assert _calculos(servidor, "cache.m4a") == 1
    (servidor.media / "audio/cache.m4a").unlink()  # la caché no necesita el archivo
    assert admin.get(f"/api/tracks/{tid}/ritmo").content == primero
    # Otro audio en el mismo tema: se calcula de nuevo
    _audio(servidor.media / "audio/cache2.m4a", 3)
    servidor.sql("UPDATE tracks SET audio_path = 'audio/cache2.m4a' WHERE id = ?", (tid,))
    assert len(_esperar(admin, tid).content) < len(primero) / 3


def test_archivo_ausente_o_danado_responde_sin_error(servidor, admin):
    ausente = _esperar(admin, _tema(servidor, "no-existe.m4a", 0))
    assert (ausente.status_code, ausente.content) == (204, b"")
    tid = _tema(servidor, "danado.m4a", 0)
    (servidor.media / "audio/danado.m4a").write_bytes(b"esto no es audio" * 500)
    assert _esperar(admin, tid).status_code == 204
    antes = servidor.registro.read_text().count("No se pudo calcular el ritmo")
    assert admin.get(f"/api/tracks/{tid}/ritmo").status_code == 204  # no insiste
    assert servidor.registro.read_text().count("No se pudo calcular el ritmo") == antes


def test_calcula_de_uno_en_uno_y_el_portal_responde(otro_servidor):
    srv = otro_servidor(MITUBE_RITMO_MAX_MB="256").arrancar()
    with srv.entrar() as c:
        ids = [_tema(srv, f"largo{i}.m4a", 240) for i in range(4)]
        for tid in ids:
            assert c.get(f"/api/tracks/{tid}/ritmo").status_code == 202
        simultaneos, demora, listos = 0, 0.0, set()
        while len(listos) < len(ids):
            procesos = subprocess.run(["ps", "-o", "args=", "--ppid", str(srv.proc.pid)],
                                      capture_output=True, text=True).stdout
            simultaneos = max(simultaneos, procesos.count("ffmpeg -nostdin"))
            inicio = time.monotonic()
            assert c.get("/api/tracks").status_code == 200
            demora = max(demora, time.monotonic() - inicio)
            listos |= {t for t in ids if c.get(f"/api/tracks/{t}/ritmo").status_code == 200}
        assert simultaneos == 1
        assert demora < 1.5


def test_la_cache_respeta_el_tope_y_los_fallos_de_disco(otro_servidor):
    srv = otro_servidor(MITUBE_RITMO_MAX_MB="0").arrancar()
    carpeta = srv.db.parent / "ritmo"
    with srv.entrar() as c:
        tid = _tema(srv, "tope.m4a", 2)
        for _ in range(100):
            c.get(f"/api/tracks/{tid}/ritmo")
            if _calculos(srv, "tope.m4a"):
                break
            time.sleep(0.1)
        assert not list(carpeta.glob("*.bin"))
        # Si no se puede escribir la caché, el ritmo se entrega de memoria
        for f in carpeta.iterdir():
            f.unlink()
        carpeta.rmdir()
        carpeta.write_text("ocupado")
        r = _esperar(c, _tema(srv, "memoria.m4a", 2))
        assert r.status_code == 200 and r.content[0] == BANDAS


def test_valor_invalido_del_tope_no_impide_arrancar(otro_servidor):
    srv = otro_servidor(MITUBE_RITMO_MAX_MB="mucho").arrancar()
    assert httpx.get(srv.url + "/api/health").status_code == 200
    assert "MITUBE_RITMO_MAX_MB" in srv.registro.read_text()
