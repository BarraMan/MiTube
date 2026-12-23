"""Listas de MiTube (compartidas), copias, importador y migración desde 8caf49b."""
import json
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import CLAVE

ESQUEMA_PREVIO = Path(__file__).parent / "esquema_8caf49b.sql"


def importar(s, listas, *opciones, crudo=None):
    datos = crudo if crudo is not None else json.dumps({"listas": listas}, ensure_ascii=False).encode()
    return subprocess.run([sys.executable, "import_listas.py", "-", *opciones], input=datos, cwd=s.codigo,
                          env={**s.env, "PYTHONIOENCODING": "utf-8"}, capture_output=True, timeout=60)


def lista(clave, temas, nombre=None, descripcion="Para probar"):
    return {"clave": clave, "nombre": nombre or f"Lista {clave}", "descripcion": descripcion, "temas": temas}


def compartidas(c):
    return {p["name"]: p for p in c.get("/api/shared-playlists").json()["playlists"]}


def ids(c, ruta):
    return [t["id"] for t in c.get(ruta).json()["tracks"]]


@pytest.fixture(scope="module")
def temas(servidor):
    return servidor.temas(6, "Compartido")


@pytest.fixture(scope="module")
def ana(servidor):
    return servidor.usuario("ana_comp")


@pytest.fixture(scope="module")
def admin(servidor):
    return servidor.entrar()


def nueva(s, c, temas, clave, **kw):
    r = importar(s, [lista(clave, temas, **kw)])
    assert r.returncode == 0, r.stderr.decode()
    return compartidas(c)[kw.get("nombre") or f"Lista {clave}"]["id"]


# ---------- Permisos ----------

def test_todos_las_ven_y_solo_el_admin_las_cambia(servidor, ana, admin, temas):
    with servidor.cliente() as anonimo:
        assert anonimo.get("/api/shared-playlists").status_code == 401
    pid = nueva(servidor, ana, temas[:3], "permisos")
    ruta = f"/api/shared-playlists/{pid}"
    d = ana.get(ruta).json()
    assert d["description"] == "Para probar" and d["track_count"] == 3 and d["duration"] == 180
    cambios = [("PUT", ruta, {"name": "Hackeada"}), ("DELETE", ruta, None),
               ("POST", f"{ruta}/tracks", {"track_ids": [temas[4]]}), ("DELETE", f"{ruta}/tracks/{temas[0]}", None),
               ("PUT", f"{ruta}/order", {"track_ids": temas[2::-1]})]
    for metodo, url, cuerpo in cambios:
        assert ana.request(metodo, url, json=cuerpo).status_code == 403, (metodo, url)
    assert ana.get(ruta).json() == d
    assert admin.put(ruta, json={"name": "Renovada", "description": "Otra"}).status_code == 200
    assert admin.post(f"{ruta}/tracks", json={"track_ids": [temas[4]]}).json()["added"] == 1
    assert admin.delete(f"{ruta}/tracks/{temas[0]}").status_code == 200
    assert admin.put(f"{ruta}/order", json={"track_ids": [temas[4], temas[1], temas[2]]}).status_code == 200
    d = ana.get(ruta).json()
    assert (d["name"], d["description"], [t["id"] for t in d["tracks"]]) == \
        ("Renovada", "Otra", [temas[4], temas[1], temas[2]])
    marca = {p["id"]: p["contains"] for p in
             ana.get("/api/shared-playlists", params={"track_id": temas[4]}).json()["playlists"]}
    assert marca[pid] is True
    assert admin.delete(ruta).status_code == 200
    assert ana.get(ruta).status_code == admin.put(ruta, json={"name": "X"}).status_code == 404
    assert ana.post(f"{ruta}/copy").status_code == 404


def test_las_privadas_siguen_siendo_privadas(servidor, ana, admin, temas):
    pid = ana.post("/api/playlists", json={"name": "Secreta de Ana", "track_ids": temas[:2]}).json()["id"]
    for metodo, sufijo in (("GET", ""), ("POST", "/copy"), ("DELETE", "")):
        assert admin.request(metodo, f"/api/playlists/{pid}{sufijo}").status_code == 404
    assert "Secreta" not in admin.get("/api/shared-playlists").text


# ---------- Copias ----------

def test_copiar_y_duplicar(servidor, ana, temas):
    compartida = nueva(servidor, ana, temas[:3], "copiable", nombre="Clásicos")
    ruta = f"/api/shared-playlists/{compartida}/copy"
    copias = [ana.post(ruta).json() for _ in range(3)]
    assert [c["name"] for c in copias] == ["Clásicos", "Clásicos (2)", "Clásicos (3)"]
    duplicada = ana.post(f"/api/playlists/{copias[1]['id']}/copy")
    assert duplicada.status_code == 201 and duplicada.json()["name"] == "Clásicos (4)"
    # La copia es independiente de la original
    pid = copias[0]["id"]
    assert ana.put(f"/api/playlists/{pid}", json={"name": "Mía"}).status_code == 200
    assert ana.delete(f"/api/playlists/{pid}/tracks/{temas[0]}").status_code == 200
    assert ids(ana, f"/api/shared-playlists/{compartida}") == temas[:3]
    assert ids(ana, f"/api/playlists/{duplicada.json()['id']}") == temas[:3]


def test_nombres_de_copia_en_los_bordes(ana):
    def crear(nombre):
        return ana.post("/api/playlists", json={"name": nombre}).json()["id"]

    def duplicar(nombre):
        return ana.post(f"/api/playlists/{crear(nombre)}/copy").json()["name"]

    assert duplicar("Éxitos (80)") == "Éxitos (80) (2)"  # el número es parte del nombre
    largo = duplicar("ñ" * 80)
    assert len(largo) == 80 and largo.endswith("ñ (2)")
    crear("CAMIÓN (2)")
    assert duplicar("Camión") == "Camión (3)"


def test_copiar_respeta_el_maximo_de_listas(servidor, temas):
    with servidor.usuario("lleno_comp") as c:
        pid = nueva(servidor, c, temas[:1], "tope")
        uid = servidor.sql("SELECT id FROM users WHERE username = 'lleno_comp'")[0][0]
        for i in range(100):
            servidor.sql("INSERT INTO playlists (user_id, name) VALUES (?,?)", (uid, f"n{i}"))
        assert c.post(f"/api/shared-playlists/{pid}/copy").status_code == 409
        assert len(c.get("/api/playlists").json()["playlists"]) == 100


# ---------- Importador ----------

def test_importador_idempotente_y_ordenado(servidor, ana, temas):
    datos = [lista("imp-b", temas[2:4]), lista("imp-a", temas[1::-1])]
    primera = importar(servidor, datos)
    assert primera.returncode == 0 and primera.stdout.decode().count(": creada (") == 2
    antes = servidor.sql("SELECT * FROM shared_playlists")
    assert importar(servidor, datos).stdout.decode().count(": sin cambios (") == 2
    assert servidor.sql("SELECT * FROM shared_playlists") == antes
    nombres = [n for n in compartidas(ana) if n.startswith("Lista imp-")]
    assert nombres == ["Lista imp-b", "Lista imp-a"]  # el orden del archivo
    pid = compartidas(ana)["Lista imp-a"]["id"]
    assert ids(ana, f"/api/shared-playlists/{pid}") == temas[1::-1]
    datos[1].update(nombre="Lista imp-a2", temas=temas[3:5])
    assert ": actualizada" in importar(servidor, datos).stdout.decode()
    assert compartidas(ana)["Lista imp-a2"]["id"] == pid
    assert ids(ana, f"/api/shared-playlists/{pid}") == temas[3:5]


def test_importador_respeta_al_administrador(servidor, ana, admin, temas):
    a = nueva(servidor, ana, temas[:2], "resp-a")
    b = nueva(servidor, ana, temas[:2], "resp-b")
    admin.delete(f"/api/shared-playlists/{a}/tracks/{temas[0]}")
    admin.delete(f"/api/shared-playlists/{b}")
    datos = [lista("resp-a", temas[2:5]), lista("resp-b", temas[2:5])]
    salida = importar(servidor, datos).stdout.decode()
    assert "la editó un administrador" in salida and "la borró un administrador" in salida
    assert ids(ana, f"/api/shared-playlists/{a}") == [temas[1]] and "Lista resp-b" not in compartidas(ana)
    prueba = importar(servidor, datos, "--forzar", "--probar").stdout.decode()
    assert prueba.count(": actualizada (") == 2 and ids(ana, f"/api/shared-playlists/{a}") == [temas[1]]
    assert importar(servidor, datos, "--forzar").stdout.decode().count(": actualizada (") == 2
    assert ids(ana, f"/api/shared-playlists/{a}") == ids(ana, f"/api/shared-playlists/{b}") == temas[2:5]
    assert importar(servidor, datos).stdout.decode().count(": sin cambios (") == 2  # ya no están editadas


def test_importador_prueba_e_ids_inexistentes(servidor, ana, temas):
    datos = [lista("falt-a", [10 ** 9, temas[0], temas[0], 10 ** 9 + 1]), lista("falt-b", [10 ** 9])]
    antes = servidor.sql("SELECT * FROM shared_playlists")
    r = importar(servidor, datos, "--probar")
    salida = r.stdout.decode()
    assert r.returncode == 0 and "MODO DE PRUEBA" in salida
    assert "ids inexistentes (2): 1000000000, 1000000001" in salida and "repetidos que se omiten: 1" in salida
    assert "ninguno de sus temas existe" in salida and "Ids inexistentes distintos: 2" in salida
    assert servidor.sql("SELECT * FROM shared_playlists") == antes
    importar(servidor, datos)
    assert compartidas(ana)["Lista falt-a"]["track_count"] == 1 and "Lista falt-b" not in compartidas(ana)


@pytest.mark.parametrize("crudo,aviso", [
    (b"{", "JSON"), (b"\xff\xfe", "UTF-8"), (b"[]", "forma"),
    (json.dumps({"listas": [lista("Mal Slug", [1])]}).encode(), "clave"),
    (json.dumps({"listas": [lista("x", [1]), lista("x", [1], nombre="Otra")]}).encode(), "repetida"),
    (json.dumps({"listas": [lista("x", [1], nombre="Ñu"), lista("y", [1], nombre="ñu")]}).encode(), "nombre repetido"),
    (json.dumps({"listas": [lista("x", [True])]}).encode(), "enteros"),
    (json.dumps({"listas": [lista("x", list(range(1, 1002)))]}).encode(), "1,001"),
    (json.dumps({"listas": [lista("x", [1], descripcion="a" * 301)]}).encode(), "300"),
])
def test_importador_rechaza_archivos_invalidos(servidor, crudo, aviso):
    antes = servidor.sql("SELECT * FROM shared_playlists")
    r = importar(servidor, None, crudo=crudo)
    assert r.returncode == 1 and aviso in r.stderr.decode() and "Traceback" not in r.stderr.decode()
    assert servidor.sql("SELECT * FROM shared_playlists") == antes


def test_borrar_un_tema_lo_quita_de_las_compartidas(servidor, ana, admin, temas):
    extra = servidor.temas(1, "Efímero")[0]
    pid = nueva(servidor, ana, [temas[0], extra], "cascada")
    assert admin.delete(f"/api/admin/tracks/{extra}").status_code == 200
    assert ids(ana, f"/api/shared-playlists/{pid}") == [temas[0]]


# ---------- Migración ----------

def test_migracion_desde_8caf49b_y_regreso(otro_servidor):
    from argon2 import PasswordHasher
    s = otro_servidor()
    con = sqlite3.connect(s.db)
    con.executescript(ESQUEMA_PREVIO.read_text(encoding="utf-8"))
    con.execute("INSERT INTO users (username, email, password_hash, role) VALUES ('admin','a@b.mx',?,'admin')",
                (PasswordHasher().hash(CLAVE),))
    con.executescript("""
        INSERT INTO settings VALUES ('sesiones_solo_cookie', '1');
        INSERT INTO sessions (token_hash, user_id, expires_at) VALUES ('viva', 1, '2099-01-01 00:00:00');
        INSERT INTO artists (name) VALUES ('Ñandú');
        INSERT INTO tracks (title, artist_id, audio_path) VALUES ('Uno', 1, 'audio/a.m4a'), ('Dos', 1, 'audio/b.m4a');
        INSERT INTO playlists (user_id, name) VALUES (1, 'De antes');
        INSERT INTO playlist_tracks (playlist_id, track_id, position) VALUES (1, 2, 1), (1, 1, 2);
    """)
    con.commit()
    tablas = [t for (t,) in con.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")]

    def volcado():
        return {t: sorted(map(repr, s.sql(f"SELECT * FROM {t}"))) for t in tablas}

    def clave():
        return s.sql("SELECT value FROM settings WHERE key = 'clave_enlaces'")

    con.close()
    antes = volcado()
    r = importar(s, [lista("previa", [1])], "--probar")  # todavía sin migrar: avisa y no toca nada
    assert r.returncode == 1 and "arranca primero" in r.stderr.decode()
    s.arrancar()
    antes["settings"] = sorted([*antes["settings"], repr(("clave_enlaces", clave()[0][0]))])
    assert volcado() == antes  # también las sesiones: nadie tiene que volver a entrar
    with s.entrar() as a:
        assert ids(a, "/api/playlists/1") == [2, 1]
        assert importar(s, [lista("nueva", [1, 2])]).returncode == 0
        assert a.post("/api/shared-playlists/1/copy").status_code == 201
    s.parar()
    con = sqlite3.connect(s.db)  # la versión anterior sigue funcionando sobre esta BD
    con.execute("PRAGMA foreign_keys = ON")
    con.executescript(ESQUEMA_PREVIO.read_text(encoding="utf-8"))
    con.execute("DELETE FROM tracks WHERE id = 1")
    con.commit()
    assert con.execute("SELECT track_id FROM shared_playlist_tracks").fetchall() == [(2,)]
    assert con.execute("PRAGMA foreign_key_check").fetchall() == []
    con.close()
