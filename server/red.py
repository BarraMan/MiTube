"""Datos de red del cliente. Las cabeceras de un proxy solo se creen si la
conexión viene de una dirección configurada en MITUBE_PROXIES_CONFIABLES;
cualquier otro cliente podría inventarlas para evadir los límites por IP."""
import ipaddress
import logging
import os

from starlette.requests import HTTPConnection

log = logging.getLogger("portal.red")


def _leer_redes(valor: str) -> list:
    redes = []
    for parte in valor.replace(",", " ").split():
        try:
            redes.append(ipaddress.ip_network(parte, strict=False))
        except ValueError:
            log.error("MITUBE_PROXIES_CONFIABLES: se ignora %r (no es una IP ni un CIDR)", parte)
    return redes


PROXIES_CONFIABLES = _leer_redes(os.environ.get("MITUBE_PROXIES_CONFIABLES", ""))
_avisado = False


def registrar_configuracion() -> None:
    log.info("Proxies confiables: %s",
             ", ".join(map(str, PROXIES_CONFIABLES)) or "ninguno (se usa la IP de la conexión)")


def _ip(texto: str):
    try:
        ip = ipaddress.ip_address(texto.strip())
    except ValueError:
        return None
    return getattr(ip, "ipv4_mapped", None) or ip


def _es_confiable(ip) -> bool:
    return ip is not None and any(ip in red for red in PROXIES_CONFIABLES)


def _conexion_confiable(request: HTTPConnection) -> bool:
    return bool(request.client) and _es_confiable(_ip(request.client.host))


def ip_cliente(request: HTTPConnection) -> str:
    """IP real del cliente: CF-Connecting-IP o, si falta, el último salto de
    X-Forwarded-For que no sea un proxy propio (los anteriores los pone el cliente)."""
    global _avisado
    directa = request.client.host if request.client else "?"
    cf = request.headers.get("cf-connecting-ip")
    xff = ",".join(request.headers.getlist("x-forwarded-for"))
    if not _conexion_confiable(request):
        if (cf or xff) and not _avisado:
            _avisado = True
            log.warning("Se ignoran cabeceras de proxy enviadas por %s. Si es tu proxy, "
                        "agrégalo a MITUBE_PROXIES_CONFIABLES.", directa)
        return directa
    if cf and (ip := _ip(cf)):
        return str(ip)
    for salto in reversed(xff.split(",")):
        ip = _ip(salto)
        if ip is None:
            break
        if not _es_confiable(ip):
            return str(ip)
    return directa


def clave_ip(ip: str) -> str:
    """Clave para limitar por IP; en IPv6 agrupa el /64, que suele ser un solo cliente."""
    dir_ip = _ip(ip)
    if dir_ip is not None and dir_ip.version == 6:
        return str(ipaddress.ip_network((dir_ip, 64), strict=False))
    return ip


def es_https(request: HTTPConnection) -> bool:
    """¿El navegador llegó por HTTPS? (el túnel o proxy puede hablarnos por HTTP)."""
    if request.url.scheme == "https" or request.headers.get("origin", "").startswith("https://"):
        return True
    return _conexion_confiable(request) and request.headers.get("x-forwarded-proto", "").lower() == "https"
