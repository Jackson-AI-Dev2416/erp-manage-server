import ipaddress
from functools import lru_cache
from urllib.parse import urlparse

from fastapi import Request

from app.core.config import Settings


def _parse_networks(csv: str) -> list[ipaddress._BaseNetwork]:
    nets: list[ipaddress._BaseNetwork] = []
    for part in csv.split(","):
        part = part.strip()
        if not part:
            continue
        nets.append(ipaddress.ip_network(part, strict=False))
    return nets


@lru_cache
def _trusted_proxy_networks(csv: str) -> tuple[ipaddress._BaseNetwork, ...]:
    return tuple(_parse_networks(csv))


@lru_cache
def _super_admin_source_networks(csv: str) -> tuple[ipaddress._BaseNetwork, ...]:
    return tuple(_parse_networks(csv))


def _ip_in_networks(ip_str: str, networks: tuple[ipaddress._BaseNetwork, ...]) -> bool:
    try:
        addr = ipaddress.ip_address(ip_str)
    except ValueError:
        return False
    return any(addr in net for net in networks)


def peer_address(request: Request) -> str | None:
    if request.client is None:
        return None
    return request.client.host


def is_trusted_proxy_peer(peer: str | None, settings: Settings) -> bool:
    if not peer:
        return False
    nets = _trusted_proxy_networks(settings.trusted_proxy_cidrs)
    return _ip_in_networks(peer, nets)


def get_client_ip(request: Request, settings: Settings) -> str:
    peer = peer_address(request)
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded and is_trusted_proxy_peer(peer, settings):
        return forwarded.split(",")[0].strip()
    if peer:
        return peer
    return "unknown"


def normalize_lan_ipv4(value: str | None) -> str | None:
    """Messenger-reported address shown next to presence. Private or loopback IPv4 only."""
    if not value:
        return None
    try:
        addr = ipaddress.ip_address(value.strip())
    except ValueError:
        return None
    if addr.version != 4 or not (addr.is_private or addr.is_loopback):
        return None
    return str(addr)


def is_super_admin_source_allowed(client_ip: str, settings: Settings) -> bool:
    if client_ip == "unknown":
        return False
    nets = _super_admin_source_networks(settings.super_admin_source_cidrs)
    return _ip_in_networks(client_ip, nets)


def is_lan_browser_origin(origin: str) -> bool:
    """HTTPS/HTTP origins from loopback, RFC1918, or *.local (employee LAN browsers)."""
    try:
        parsed = urlparse(origin)
    except ValueError:
        return False
    if parsed.scheme not in ("https", "http"):
        return False
    host = parsed.hostname
    if not host:
        return False
    if host == "localhost" or host.endswith(".local"):
        return True
    try:
        addr = ipaddress.ip_address(host)
    except ValueError:
        return False
    return addr.is_private or addr.is_loopback
