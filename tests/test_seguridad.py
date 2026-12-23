"""Una prueba por cada hallazgo de la revisión de seguridad."""
import json
import socket
import statistics
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
import pytest
from conftest import CLAVE

MB = 1024 * 1024
LIMITE = "limite-de-prueba"


def ocupado(s) -> int:
    """Bytes en temporales, contando los ya borrados del directorio pero aún abiertos."""
    total = sum(f.stat().st_size for f in s.tmpdir.rglob("*") if f.is_file())
    for fd in Path(f"/proc/{s.proc.pid}/fd").iterdir():
        try:
            if "(deleted)" in str(fd.readlink()) and str(s.tmpdir) in str(fd.readlink()):
                total += fd.stat().st_size
        except OSError:
            pass
    return total


def subir_crudo(s, cabeceras: dict, chunked: bool, mb: int = 20) -> tuple[int, int]:
    """Envía `mb` MB como multipart. Devuelve (estado, máximo de bytes que llegó a disco)."""
    inicio = (f"--{LIMITE}\r\nContent-Disposition: form-data; name=\"media\"; filename=\"a.mp3\"\r\n"
              "Content-Type: audio/mpeg\r\n\r\n").encode()
    fin = f"\r\n--{LIMITE}--\r\n".encode()
    lineas = ["POST /api/admin/tracks HTTP/1.1", "Host: prueba", "Connection: close",
              f"Content-Type: multipart/form-data; boundary={LIMITE}",
              "Transfer-Encoding: chunked" if chunked else f"Content-Length: {len(inicio) + mb * MB + len(fin)}",
              *(f"{k}: {v}" for k, v in cabeceras.items())]
    pico = 0
    with socket.create_connection(("127.0.0.1", s.puerto), timeout=30) as c:
        c.sendall(("\r\n".join(lineas) + "\r\n\r\n").encode())
        try:
            for trozo in (inicio, *[b"\0" * MB] * mb, fin):
                c.sendall(b"%x\r\n%s\r\n" % (len(trozo), trozo) if chunked else trozo)
                pico = max(pico, ocupado(s))
            if chunked:
                c.sendall(b"0\r\n\r\n")
        except OSError:
            pass  # el servidor cerró antes de recibirlo todo
        try:
            respuesta = c.recv(4096)
        except ConnectionResetError:
            respuesta = b""
    return int(respuesta.split()[1]) if respuesta else 0, pico


# ---------- 1. Subidas sin autorización ----------

@pytest.mark.parametrize("chunked", [False, True])
def test_subida_sin_permiso_no_toca_el_disco(servidor, chunked):
    estado, pico = subir_crudo(servidor, {}, chunked)
    assert estado == 401 and pico == 0
    with servidor.usuario(f"normal_{int(chunked)}") as u:
        estado, pico = subir_crudo(servidor, {"Authorization": u.headers["Authorization"]}, chunked)
    assert estado == 403 and pico == 0


def test_subida_de_admin_si_se_mide_en_disco(servidor):
    """Control de la prueba anterior: con permiso, el mismo cuerpo sí llega a disco."""
    with servidor.entrar() as a:
        estado, pico = subir_crudo(servidor, {"Authorization": a.headers["Authorization"]}, True)
    assert estado in (400, 422) and pico > MB
    # El temporal se cierra después de enviar la respuesta: con la máquina ocupada tarda un poco
    fin = time.monotonic() + 10
    while ocupado(servidor) and time.monotonic() < fin:
        time.sleep(0.02)
    assert ocupado(servidor) == 0


def test_content_length_excesivo_se_rechaza_sin_leer(servidor):
    with servidor.entrar() as a, socket.create_connection(("127.0.0.1", servidor.puerto), timeout=10) as c:
        c.sendall((f"POST /api/admin/tracks HTTP/1.1\r\nHost: x\r\nContent-Length: {600 * MB}\r\n"
                   f"Authorization: {a.headers['Authorization']}\r\n\r\n").encode())
        assert b" 413 " in c.recv(200)


def test_subida_chunked_se_corta_al_pasar_el_limite(servidor):
    """El límite real se cuenta aunque no haya Content-Length (con uno pequeño, en el proceso)."""
    codigo = (
        "import asyncio, server.main as m\n"
        "m.MAX_CUERPO_SUBIDA = 1000\n"
        "leidos = 0\n"
        "async def app(scope, receive, send):\n"
        "    while (await receive()).get('more_body'): pass\n"
        "async def receive():\n"
        "    global leidos; leidos += 1\n"
        "    return {'type': 'http.request', 'body': b'x' * 400, 'more_body': True}\n"
        "async def main():\n"
        "    try: await m.LimiteCuerpo(app)({'type': 'http', 'path': '/api/admin/tracks', 'headers': []}, receive, None)\n"
        "    except m.HTTPException as e: print(e.status_code, leidos)\n"
        "asyncio.run(main())\n")
    r = servidor.python("-c", codigo)
    assert r.stdout.split() == ["413", "3"], r.stderr


# ---------- 13. Topes de JSON y de memoria ----------

def test_json_grande_rechazado(servidor):
    with servidor.cliente() as c:
        cuerpo = json.dumps({"username": "a" * 300_000, "password": "x"})
        assert c.post("/api/auth/login", content=cuerpo, headers={"Content-Type": "application/json"}).status_code == 413
        partes = (b"x" * 65536 for _ in range(8))
        r = c.post("/api/auth/login", content=partes, headers={"Content-Type": "application/json"})
        assert r.status_code == 413


def test_cubetas_con_tope_y_limpieza(monkeypatch):
    from server import limites
    reloj = [1000.0]
    monkeypatch.setattr(limites.time, "monotonic", lambda: reloj[0])
    monkeypatch.setattr(limites, "MAX_CLAVES", 50)
    p, f = limites.LimitePeticiones(), limites.FrenoAcceso()
    for i in range(500):
        p.excede(f"ip{i}", 10, 60)
        f.fallo(f"id:{i}", "ip")
    assert len(p._cubetas) == 50 and len(f._pares) == 50 and len(f._cuentas) == 50
    reloj[0] += 121
    p.excede("nueva", 10, 60)
    assert list(p._cubetas) == ["nueva"]


# ---------- 4. IP del cliente ----------

def test_proxy_confiable_y_no_confiable(servidor, otro_servidor):
    def ips(s, cabeceras):
        r = httpx.post(s.url + "/api/auth/login", headers=cabeceras,
                       json={"username": "admin", "password": CLAVE})
        assert r.status_code == 200, r.text
        return s.sql("SELECT ip FROM sessions ORDER BY id DESC LIMIT 1")[0][0]

    assert ips(servidor, {"CF-Connecting-IP": "203.0.113.7", "X-Forwarded-For": "1.1.1.1"}) == "203.0.113.7"
    # Sin CF: el último salto que no es proxy propio, no lo que el cliente haya antepuesto
    assert ips(servidor, {"X-Forwarded-For": "6.6.6.6, 203.0.113.8"}) == "203.0.113.8"
    assert "Proxies confiables: 127.0.0.1/32" in servidor.registro.read_text()

    s = otro_servidor(proxies="").arrancar()
    assert ips(s, {"CF-Connecting-IP": "203.0.113.7", "X-Forwarded-For": "203.0.113.8"}) == "127.0.0.1"
    texto = s.registro.read_text()
    assert "Proxies confiables: ninguno" in texto and "Se ignoran cabeceras de proxy" in texto


def test_no_se_evade_el_limite_inventando_cabeceras(otro_servidor):
    s = otro_servidor(proxies="").arrancar()
    estados = []
    for i in range(12):
        with s.cliente(ip=f"203.0.113.{i}") as c:
            estados.append(c.post("/api/auth/login", json={"username": f"n{i}", "password": "x"}).status_code)
    assert estados[-1] == 429


# ---------- 5 y 6. Bloqueo y enumeración ----------

def fallar(s, cuenta, ip, veces):
    with s.cliente(ip) as c:
        return [c.post("/api/auth/login", json={"username": cuenta, "password": "Mala#123456"}).status_code
                for _ in range(veces)]


def test_los_fallos_de_otra_ip_no_bloquean_al_titular(servidor):
    servidor.usuario("titular").close()
    assert fallar(servidor, "titular", "203.0.113.20", 6) == [401] * 5 + [423]
    with servidor.cliente("203.0.113.20") as atacante:
        r = atacante.post("/api/auth/login", json={"username": "titular", "password": CLAVE})
        assert r.status_code == 423 and int(r.headers["retry-after"]) <= 60 and "1 minuto." in r.json()["detail"]
    servidor.entrar("titular", ip="203.0.113.21").close()


def test_espera_progresiva(monkeypatch):
    from server import limites
    reloj = [1000.0]
    monkeypatch.setattr(limites.time, "monotonic", lambda: reloj[0])
    f = limites.FrenoAcceso()
    esperas = []
    for _ in range(11):
        f.fallo("id:1", "ip")
        esperas.append(f.espera("id:1", "ip"))
        reloj[0] += esperas[-1]
    assert esperas == [0] * 4 + [60, 120, 240, 480, 900, 900, 900]
    assert f.espera("id:1", "otra") == 0
    f.exito("id:1", "ip")
    assert f.espera("id:1", "ip") == 0


def test_tope_global_exceptua_ips_con_sesion(servidor):
    servidor.usuario("saturada").close()
    casa = "203.0.113.40"
    with servidor.entrar("saturada", ip=casa) as abierta:
        for i in range(10):
            fallar(servidor, "saturada", f"203.0.114.{i}", 4)
        with servidor.cliente("203.0.113.41") as c:
            r = c.post("/api/auth/login", json={"username": "saturada", "password": CLAVE})
            assert r.status_code == 429 and "intentos fallidos" in r.json()["detail"]
        servidor.entrar("saturada", ip=casa).close()   # equipo conocido: entra
        assert abierta.get("/api/auth/me").status_code == 200  # y las sesiones siguen vivas


def test_cuenta_inexistente_indistinguible(servidor):
    servidor.usuario("existente").close()
    assert (fallar(servidor, "existente", "203.0.113.50", 6)
            == fallar(servidor, "inexistente", "203.0.113.51", 6))
    tiempos = {"existente": [], "tampoco_existe": []}
    for ronda in range(8):
        for nombre, lista in tiempos.items():
            t = time.perf_counter()
            fallar(servidor, nombre, f"203.0.115.{ronda // 4 + 1}", 1)
            lista.append(time.perf_counter() - t)
    a, b = (statistics.median(v) for v in tiempos.values())
    assert 0.5 < a / b < 2, (a, b)


# ---------- 2 y 3. Cookie, CSRF y tokens en URL ----------

def test_cookie_y_csrf(servidor):
    with servidor.cliente() as c:
        r = c.post("/api/auth/login", json={"username": "admin", "password": CLAVE})
        cookie = r.headers["set-cookie"].lower()
        assert "httponly" in cookie and "samesite=lax" in cookie and "; secure" not in cookie
        assert c.get("/api/auth/me").status_code == 200
        # Con cookie, modificar exige la cabecera de la aplicación
        assert c.post("/api/admin/genres", json={"name": "CSRF"}).status_code == 403
        assert c.post("/api/auth/logout").status_code == 403
        app = {"X-Requested-With": "MiTube"}
        assert c.post("/api/admin/genres", json={"name": "CSRF"}, headers=app).status_code == 201
        assert c.post("/api/auth/logout", headers=app).status_code == 200
        assert c.get("/api/auth/me").status_code == 401


def test_cookie_secure_con_https(servidor):
    for cabeceras in ({"X-Forwarded-Proto": "https"}, {"Origin": "https://musica.example"}):
        with servidor.cliente() as c:
            r = c.post("/api/auth/login", headers=cabeceras, json={"username": "admin", "password": CLAVE})
            assert "; secure" in r.headers["set-cookie"].lower()


def test_token_en_url_ya_no_sirve(servidor):
    with servidor.entrar() as a, servidor.cliente() as c:
        token = a.headers["Authorization"][7:]
        for ruta in ("/api/auth/me", "/api/stream/1/audio", "/api/cover/1", "/api/download/1/audio"):
            assert c.get(ruta, params={"t": token}).status_code == 401


def test_cabeceras(servidor):
    with servidor.cliente(Origin="https://otro.example") as c:
        r = c.get("/")
        csp = r.headers["content-security-policy"]
        assert "script-src 'self' https://www.gstatic.com/" in csp and "unsafe-inline" not in csp and "*" not in csp
        assert "access-control-allow-origin" not in r.headers
        assert c.get("/api/health").headers["cache-control"] == "no-store"
        for ruta in ("/docs", "/redoc", "/openapi.json"):
            assert c.get(ruta).status_code == 404


def test_la_validacion_no_repite_la_contrasena(servidor):
    with servidor.cliente() as c:
        r = c.post("/api/auth/login", json={"username": "", "password": ["Secreta#999"]})
        assert r.status_code == 422 and "Secreta" not in r.text


# ---------- 7. Sesiones ----------

def test_cambiar_contrasena_cierra_las_demas_sesiones(servidor):
    actual = servidor.usuario("cambia")
    otra = servidor.entrar("cambia")
    r = actual.post("/api/auth/change-password", json={"current": CLAVE, "new": "Nueva#Clave2026"})
    assert r.status_code == 200
    assert actual.get("/api/auth/me").status_code == 200
    assert otra.get("/api/auth/me").status_code == 401


def test_restablecer_contrasena_cierra_sesiones(servidor):
    u = servidor.usuario("restablecida")
    uid = u.get("/api/auth/me").json()["id"]
    with servidor.entrar() as a:
        datos = {"username": "restablecida", "email": "restablecida@prueba.mx"}
        assert a.put(f"/api/admin/users/{uid}", json=datos).status_code == 200
        assert u.get("/api/auth/me").status_code == 200  # editar otros datos no cierra la sesión
        assert a.put(f"/api/admin/users/{uid}", json={**datos, "password": "Nueva#Clave2026"}).status_code == 200
    assert u.get("/api/auth/me").status_code == 401


def test_vida_maxima_de_la_sesion(servidor):
    u = servidor.usuario("antigua")
    uid = u.get("/api/auth/me").json()["id"]
    servidor.sql("UPDATE sessions SET created_at = datetime('now', '-31 days') WHERE user_id = ?", (uid,))
    assert u.get("/api/auth/me").status_code == 401


# ---------- 8, 9, 12, 14 y 17. Usuarios ----------

def test_actualizar_usuario_es_todo_o_nada(servidor):
    u = servidor.usuario("atomico")
    uid = u.get("/api/auth/me").json()["id"]
    with servidor.entrar() as a:
        r = a.put(f"/api/admin/users/{uid}", json={"username": "otro_nombre", "email": "o@prueba.mx",
                                                  "role": "admin", "password": "debil"})
        assert r.status_code == 400
    assert servidor.sql("SELECT username, role FROM users WHERE id = ?", (uid,)) == [("atomico", "user")]


def test_registro_cerrado_en_instalacion_nueva(servidor):
    with servidor.cliente() as c:
        assert c.get("/api/auth/config").json() == {"public_registration": False}
        r = c.post("/api/auth/register", json={"username": "nuevo", "email": "n@prueba.mx", "password": CLAVE})
        assert r.status_code == 403


def test_nombre_con_salto_de_linea(servidor):
    with servidor.entrar() as a:
        r = a.post("/api/admin/users", json={"username": "salto\n", "email": "s@prueba.mx", "password": CLAVE})
        assert r.status_code == 400


def test_dos_admins_no_pueden_quitarse_el_rol_a_la_vez(otro_servidor):
    s = otro_servidor().arrancar()
    a, b = s.entrar(), s.usuario("segundo", "admin")
    ids = {c: c.get("/api/auth/me").json() for c in (a, b)}
    for _ in range(15):
        barrera = threading.Barrier(2)

        def degradar(quien, a_quien):
            u = ids[a_quien]
            barrera.wait()
            quien.put(f"/api/admin/users/{u['id']}",
                      json={"username": u["username"], "email": u["email"], "role": "user"})

        with ThreadPoolExecutor(2) as ex:
            list(ex.map(degradar, (a, b), (b, a)))
        assert s.sql("SELECT COUNT(*) FROM users WHERE role = 'admin' AND is_active = 1")[0][0] == 1
        s.sql("UPDATE users SET role = 'admin'")


def test_error_de_integridad_no_deja_la_bd_bloqueada(tmp_path, servidor):
    codigo = (
        "import sqlite3\n"
        "from server.database import *\n"
        "init_db()\n"
        "execute(\"INSERT INTO genres (name) VALUES ('Rock')\")\n"
        "try: execute(\"INSERT INTO genres (name) VALUES ('ROCK')\")\n"
        "except sqlite3.IntegrityError: pass\n"
        "c = sqlite3.connect(DB_PATH, timeout=0.2)\n"
        "c.execute(\"INSERT INTO genres (name) VALUES ('Jazz')\"); c.commit(); print('libre')\n")
    r = subprocess.run([sys.executable, "-c", codigo], cwd=servidor.codigo, capture_output=True, text=True,
                       env={**servidor.env, "MITUBE_DB": str(tmp_path / "x.db")})
    assert r.stdout.strip() == "libre", r.stderr


# ---------- 10. Memoria de argon2 ----------

def test_logins_simultaneos_no_disparan_la_memoria(otro_servidor):
    s = otro_servidor().arrancar()

    def intento(i):
        with s.cliente(f"203.0.116.{i}") as c:
            return c.post("/api/auth/login", json={"username": f"x{i}", "password": "y"}).status_code

    with ThreadPoolExecutor(30) as ex:
        assert set(ex.map(intento, range(30))) <= {401, 429}
    pico = next(int(x.split()[1]) for x in Path(f"/proc/{s.proc.pid}/status").read_text().splitlines()
                if x.startswith("VmHWM"))
    assert pico < 450 * 1024, f"{pico // 1024} MB"


# ---------- 18. Instalación ----------

def test_seed_rechaza_contrasena_debil_solo_al_crear(otro_servidor):
    s = otro_servidor(ADMIN_INITIAL_PASSWORD="debil")
    r = s.python("seed.py")
    assert r.returncode != 0 and "ADMIN_INITIAL_PASSWORD" in r.stderr
    s.env["ADMIN_INITIAL_PASSWORD"] = CLAVE
    assert s.python("seed.py").returncode == 0
    s.env["ADMIN_INITIAL_PASSWORD"] = "debil"
    assert s.python("seed.py").returncode == 0  # ya hay admin: el arranque no se interrumpe
