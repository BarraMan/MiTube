"""Listas de reproducción: aislamiento entre usuarios, límites, orden y cascadas."""
import uuid

import pytest


@pytest.fixture(scope="module")
def ana(servidor):
    return servidor.usuario("ana_listas")


@pytest.fixture(scope="module")
def beto(servidor):
    return servidor.usuario("beto_listas")


@pytest.fixture(scope="module")
def temas(servidor):
    return servidor.temas(6)


def crear(c, temas=(), nombre=None):
    r = c.post("/api/playlists", json={"name": nombre or f"L{uuid.uuid4().hex[:10]}", "track_ids": list(temas)})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def orden(c, pid):
    return [t["id"] for t in c.get(f"/api/playlists/{pid}").json()["tracks"]]


def test_requiere_sesion(servidor):
    with servidor.cliente() as c:
        assert c.get("/api/playlists").status_code == 401
        assert c.post("/api/playlists", json={"name": "X"}).status_code == 401


def test_ciclo_completo(ana, temas):
    pid = crear(ana, temas[:2], "  Para   manejar \n")
    lista = ana.get(f"/api/playlists/{pid}").json()
    assert lista["name"] == "Para manejar" and lista["track_count"] == 2 and lista["duration"] == 120
    r = ana.post(f"/api/playlists/{pid}/tracks", json={"track_ids": [temas[2], temas[0], 10 ** 9]})
    assert r.json() == {"added": 1, "skipped": 1, "missing": 1, "track_count": 3}
    assert orden(ana, pid) == temas[:3]
    assert ana.put(f"/api/playlists/{pid}", json={"name": "Carretera"}).json()["name"] == "Carretera"
    assert ana.delete(f"/api/playlists/{pid}/tracks/{temas[1]}").status_code == 200
    assert ana.delete(f"/api/playlists/{pid}/tracks/{temas[1]}").status_code == 404
    nuevo = [temas[2], temas[0]]
    assert ana.put(f"/api/playlists/{pid}/order", json={"track_ids": nuevo}).status_code == 200
    assert orden(ana, pid) == nuevo
    contiene = {p["id"]: p["contains"] for p in
                ana.get("/api/playlists", params={"track_id": temas[0]}).json()["playlists"]}
    assert contiene[pid] is True
    assert ana.delete(f"/api/playlists/{pid}").status_code == 200
    assert ana.get(f"/api/playlists/{pid}").status_code == 404


def test_lista_ajena_responde_404_en_todo(ana, beto, temas, servidor):
    pid = crear(ana, temas[:2])
    with servidor.entrar() as admin:  # el administrador tampoco puede verlas
        for c in (beto, admin):
            intentos = [
                ("GET", "", None), ("PUT", "", {"name": "robada"}), ("DELETE", "", None),
                ("POST", "/tracks", {"track_ids": [temas[3]]}),
                ("DELETE", f"/tracks/{temas[0]}", None),
                ("PUT", "/order", {"track_ids": temas[:2][::-1]}),
            ]
            for metodo, sufijo, cuerpo in intentos:
                ajena = c.request(metodo, f"/api/playlists/{pid}{sufijo}", json=cuerpo)
                inexistente = c.request(metodo, f"/api/playlists/999999{sufijo}", json=cuerpo)
                assert ajena.status_code == 404, (metodo, sufijo)
                assert ajena.json() == inexistente.json()  # no revela que existe
            assert pid not in [p["id"] for p in c.get("/api/playlists").json()["playlists"]]
    assert orden(ana, pid) == temas[:2]


def test_nombres(ana, beto):
    crear(ana, nombre="Ñandú")
    assert ana.post("/api/playlists", json={"name": "ñANDÚ"}).status_code == 409
    crear(ana, nombre="Nandu")   # los acentos sí distinguen
    crear(beto, nombre="Ñandú")  # cada usuario tiene sus propios nombres
    assert ana.post("/api/playlists", json={"name": " \t "}).status_code == 400
    assert ana.post("/api/playlists", json={"name": "x" * 81}).status_code == 422


def test_orden_incompleto_o_con_repetidos_se_rechaza(ana, temas):
    pid = crear(ana, temas[:3])
    for malo in (temas[:2], temas[:4], [temas[0], temas[0], temas[1]]):
        assert ana.put(f"/api/playlists/{pid}/order", json={"track_ids": malo}).status_code == 409
    assert orden(ana, pid) == temas[:3]


def test_limites(servidor):
    c = servidor.usuario("limites_listas")
    muchos = servidor.temas(1001, "Relleno")
    assert c.post("/api/playlists", json={"name": "a", "track_ids": muchos}).status_code == 422
    pid = crear(c, muchos[:1000])
    r = c.post(f"/api/playlists/{pid}/tracks", json={"track_ids": muchos[1000:]})
    assert r.status_code == 409 and "1,000" in r.json()["detail"]
    assert c.put(f"/api/playlists/{pid}/order", json={"track_ids": muchos[:1000][::-1]}).status_code == 200
    assert orden(c, pid)[0] == muchos[999]
    for _ in range(99):
        crear(c)
    assert c.post("/api/playlists", json={"name": "una más"}).status_code == 409


def test_identificadores_fuera_de_rango(ana):
    assert ana.get("/api/playlists/99999999999999999999").status_code == 422
    assert ana.post("/api/playlists", json={"name": "z", "track_ids": [2 ** 70]}).status_code == 422


def test_borrar_tema_o_usuario_borra_en_cascada(servidor, temas):
    c = servidor.usuario("cascada_listas")
    victima, queda = servidor.temas(2, "Cascada")
    pid = crear(c, [victima, queda])
    with servidor.entrar() as admin:
        assert admin.delete(f"/api/admin/tracks/{victima}").status_code == 200
        assert orden(c, pid) == [queda]
        uid = c.get("/api/auth/me").json()["id"]
        assert admin.delete(f"/api/admin/users/{uid}").status_code == 200
    assert servidor.sql("SELECT COUNT(*) FROM playlists WHERE id = ?", (pid,)) == [(0,)]
    assert servidor.sql("SELECT COUNT(*) FROM playlist_tracks WHERE playlist_id = ?", (pid,)) == [(0,)]
