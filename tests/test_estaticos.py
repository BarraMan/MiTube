"""Interfaz con versión en la URL y app instalable (manifiesto y service worker)."""
import json
import re
import struct

import httpx
import pytest

SIN_CACHE = "no-cache"


@pytest.fixture(scope="module")
def web(servidor):
    with httpx.Client(base_url=servidor.url) as c:
        yield c


def _version(web):
    return re.search(r'src="/v/([0-9a-f]{12})/js/app\.js"', web.get("/").text)[1]


def test_html_apunta_a_estaticos_con_version(web):
    r = web.get("/")
    assert r.headers["cache-control"] == SIN_CACHE and r.headers["cdn-cache-control"] == "no-store"
    assert not re.search(r'(href|src)="(css|js|icons)/', r.text)
    v = _version(web)
    for ruta in ("css/app.css", "js/app.js", "js/visuales/siluetas.js"):
        r = web.get(f"/v/{v}/{ruta}")
        assert r.status_code == 200 and "immutable" in r.headers["cache-control"]
        assert r.headers["x-content-type-options"] == "nosniff"


def test_otra_version_no_se_guarda_en_un_cdn(web):
    r = web.get("/v/000000000000/js/app.js")
    assert r.status_code == 404 and r.headers["cache-control"] == "no-store"
    v = _version(web)
    for ruta in ("", "js", "no-existe.js", "../server/main.py", "%2e%2e/server/main.py"):
        assert web.get(f"/v/{v}/{ruta}").status_code == 404


def test_rutas_anteriores_siguen_disponibles(web):
    for ruta in ("/css/app.css", "/js/app.js", "/static/js/app.js"):
        r = web.get(ruta)
        assert r.status_code == 200 and r.headers["cache-control"] == SIN_CACHE


def test_manifiesto_e_iconos(web):
    r = web.get("/manifest.webmanifest")
    assert r.headers["cache-control"] == SIN_CACHE and r.headers["cdn-cache-control"] == "no-store"
    assert r.headers["content-type"].startswith("application/manifest+json")
    m = json.loads(r.text)
    assert m["display"] == "standalone" and m["start_url"] == "/"
    assert {(i["sizes"], i["purpose"]) for i in m["icons"]} == {
        ("192x192", "any"), ("512x512", "any"), ("192x192", "maskable"), ("512x512", "maskable")}
    apple = re.search(r'apple-touch-icon" href="([^"]+)"', web.get("/").text)[1]
    for url, lado in [(i["src"], int(i["sizes"].split("x")[0])) for i in m["icons"]] + [(apple, 180)]:
        png = web.get(url)
        assert png.headers["content-type"] == "image/png"
        assert struct.unpack(">II", png.content[16:24]) == (lado, lado)


def test_service_worker_solo_guarda_la_interfaz(web):
    r = web.get("/sw.js")
    assert r.headers["cache-control"] == SIN_CACHE and r.headers["cdn-cache-control"] == "no-store"
    assert "javascript" in r.headers["content-type"]
    v = _version(web)
    assert f'const VERSION = "{v}"' in r.text and "__" not in r.text
    archivos = json.loads(re.search(r"const INTERFAZ = (\[.*?\]);", r.text)[1])
    assert "/" in archivos and not [a for a in archivos if a.startswith("/api")]
    for a in archivos:
        assert web.get(a).status_code == 200, a
    # Todo lo que importa un módulo está en la lista: la app abre completa sin conexión
    for a in [a for a in archivos if a.endswith(".js")]:
        for rel in re.findall(r"from '(\.[^']+)'", web.get(a).text):
            assert str(httpx.URL(f"http://x{a}").join(rel).path) in archivos


def test_politica_de_contenido(web):
    csp = web.get("/").headers["content-security-policy"]
    # Lo único ajeno son las tres carpetas del SDK de Google Cast
    guiones = re.search("script-src ([^;]+);", csp)[1].split()
    assert guiones[0] == "'self'" and len(guiones) == 4
    assert all(re.fullmatch(r"https://www\.gstatic\.com/[a-z0-9/]+/", g) for g in guiones[1:])
    for regla in ("default-src 'none'", "connect-src 'self';", "media-src 'self';", "manifest-src 'self'", "worker-src 'self'"):
        assert regla in csp
    assert "unsafe" not in csp


def test_cerrar_sesion_borra_la_cache_del_navegador(servidor):
    with servidor.entrar() as c:
        r = c.post("/api/auth/logout", headers={"X-Requested-With": "MiTube"})
        assert r.status_code == 200 and r.headers["clear-site-data"] == '"cache"'
        assert c.get("/api/tracks/1/ritmo").status_code == 401
