"""Servidor propio para las pruebas: BD, medios y temporales desechables.
test_portal.py no lo usa; ese archivo prueba un servidor ya arrancado."""
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx
import pytest

RAIZ = Path(__file__).resolve().parent.parent
CLAVE = "Prueba#Segura2026"


class Cliente(httpx.Client):
    """httpx no admite `with` sobre un cliente que ya hizo peticiones."""

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


class Servidor:
    def __init__(self, base: Path, codigo: Path = RAIZ, tmpdir: Path | None = None,
                 proxies: str = "127.0.0.1", extra: tuple = ("--no-proxy-headers",), **entorno):
        self.base, self.codigo = base, codigo
        self.db, self.media = base / "portal.db", base / "media"
        self.tmpdir = tmpdir or base / "tmp"
        for d in (base, self.tmpdir):
            d.mkdir(parents=True, exist_ok=True)
        self.env = {**os.environ, "MITUBE_DB": str(self.db), "MITUBE_MEDIA": str(self.media),
                    "MITUBE_PROXIES_CONFIABLES": proxies, "TMPDIR": str(self.tmpdir),
                    "ADMIN_INITIAL_PASSWORD": CLAVE, "PYTHONDONTWRITEBYTECODE": "1", **entorno}
        self.extra = extra
        self.registro = base / "servidor.log"
        self.proc = None

    def python(self, *args):
        return subprocess.run([sys.executable, *args], cwd=self.codigo, env=self.env,
                              capture_output=True, text=True, timeout=120)

    def arrancar(self):
        r = self.python("seed.py")
        assert r.returncode == 0, r.stderr
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.puerto = s.getsockname()[1]
        self.url = f"http://127.0.0.1:{self.puerto}"
        with open(self.registro, "ab") as log:
            self.proc = subprocess.Popen(
                [sys.executable, "-m", "uvicorn", "server.main:app", "--host", "127.0.0.1",
                 "--port", str(self.puerto), *self.extra],
                cwd=self.codigo, env=self.env, stdout=log, stderr=subprocess.STDOUT)
        for _ in range(150):
            try:
                if httpx.get(self.url + "/api/health").status_code == 200:
                    return self
            except httpx.TransportError:
                time.sleep(0.1)
        raise RuntimeError(self.registro.read_text())

    def parar(self):
        if self.proc:
            self.proc.terminate()
            self.proc.wait(15)
            self.proc = None

    def sql(self, sql, params=()):
        con = sqlite3.connect(self.db, timeout=15)
        con.execute("PRAGMA foreign_keys = ON")
        try:
            filas = con.execute(sql, params).fetchall()
            con.commit()
            return filas
        finally:
            con.close()

    _ip = 0

    def cliente(self, ip: str | None = None, **cabeceras) -> Cliente:
        """Cliente con su propia IP simulada: así una prueba no agota los límites de otra."""
        if ip is None:
            Servidor._ip += 1
            ip = f"198.51.{Servidor._ip // 250}.{Servidor._ip % 250 + 1}"
        return Cliente(base_url=self.url, timeout=60, headers={"CF-Connecting-IP": ip, **cabeceras})

    def entrar(self, usuario="admin", clave=CLAVE, ip=None) -> Cliente:
        """Cliente autenticado con Bearer, como los scripts."""
        c = self.cliente(ip)
        r = c.post("/api/auth/login", json={"username": usuario, "password": clave})
        assert r.status_code == 200, r.text
        c.cookies.clear()
        c.headers["Authorization"] = f"Bearer {r.json()['token']}"
        return c

    def usuario(self, nombre: str, rol="user") -> Cliente:
        with self.entrar() as a:
            r = a.post("/api/admin/users", json={"username": nombre, "email": f"{nombre}@prueba.mx",
                                                 "password": CLAVE, "role": rol})
            assert r.status_code == 201, r.text
        return self.entrar(nombre)

    def temas(self, n: int, prefijo="Tema") -> list[int]:
        """Temas sin archivo: bastan para probar listas y búsquedas."""
        self.sql("INSERT OR IGNORE INTO artists (name) VALUES ('Artista de prueba')")
        aid = self.sql("SELECT id FROM artists WHERE name = 'Artista de prueba'")[0][0]
        ids = []
        con = sqlite3.connect(self.db, timeout=15)
        for i in range(n):
            ids.append(con.execute(
                "INSERT INTO tracks (title, artist_id, duration_seconds, audio_path) VALUES (?,?,60,'audio/x.m4a')",
                (f"{prefijo} {i}", aid)).lastrowid)
        con.commit()
        con.close()
        return ids


@pytest.fixture(scope="session")
def servidor(tmp_path_factory):
    """Con los temporales en /dev/shm: otro sistema de archivos que el de medios."""
    otro = Path(tempfile.mkdtemp(dir="/dev/shm")) if os.path.isdir("/dev/shm") else None
    s = Servidor(tmp_path_factory.mktemp("portal"), tmpdir=otro)
    try:
        yield s.arrancar()
    finally:
        s.parar()
        if otro:
            shutil.rmtree(otro, ignore_errors=True)


@pytest.fixture
def otro_servidor(tmp_path):
    """Fábrica de servidores con configuración propia."""
    creados = []

    def crear(**kw):
        s = Servidor(tmp_path / f"s{len(creados)}", **kw)
        creados.append(s)
        return s

    yield crear
    for s in creados:
        s.parar()


def ffmpeg(*args) -> None:
    subprocess.run(["ffmpeg", "-y", "-v", "error", *map(str, args)], check=True, timeout=180)
