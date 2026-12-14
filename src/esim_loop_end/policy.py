import asyncio
import ipaddress
import re
import socket
from dataclasses import dataclass

IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address


class Denied(Exception):
    pass


def normalize(host: str) -> str:
    if not isinstance(host, str) or not host or "%" in host or not host.isascii():
        raise ValueError("invalid host")
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        name = host.removesuffix(".").lower()
        labels = name.split(".")
        if len(name) > 253 or labels[-1].isdigit() or any(
            not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
            for label in labels
        ):
            raise ValueError("invalid DNS name") from None
        try:
            socket.inet_aton(name)
        except OSError:
            return name
        raise ValueError("ambiguous address") from None
    return str(getattr(ip, "ipv4_mapped", None) or ip)


@dataclass(frozen=True)
class Endpoint:
    host: str
    port: int

    def __post_init__(self):
        object.__setattr__(self, "host", normalize(self.host))
        if type(self.port) is not int or not 1 <= self.port <= 65535:
            raise ValueError("invalid port")

    @classmethod
    def parse(cls, value: str, default_port=None):
        if not isinstance(value, str):
            raise TypeError("invalid endpoint")
        match = re.fullmatch(r"(\[[^\]]+\]|[^:\[\]]+)(?::([0-9]{1,5}))?", value)
        if not match:
            raise ValueError("expected host:port or [IPv6]:port")
        host, port = match.groups()
        if host.startswith("["):
            host = str(ipaddress.IPv6Address(host[1:-1]))
        return cls(host, int(port) if port else default_port)

    @property
    def authority(self):
        host = f"[{self.host}]" if ":" in self.host else self.host
        return f"{host}:{self.port}"

    @property
    def ip(self):
        try:
            return ipaddress.ip_address(self.host)
        except ValueError:
            return None

    @property
    def family(self):
        return socket.AF_INET6 if ":" in self.host else socket.AF_INET


def acceptable(ip: IPAddress) -> bool:
    return not (
        ip.is_unspecified or ip.is_multicast or ip.is_link_local
        or ip == ipaddress.ip_address("255.255.255.255")
        or ip in ipaddress.ip_network("0.0.0.0/8")
        or (ip in ipaddress.ip_network("::/96") and not ip.is_loopback)
    )


async def resolve(target: Endpoint, allowed: frozenset[Endpoint], blocked: frozenset[Endpoint]):
    if target not in allowed:
        raise Denied
    if target.ip:
        candidates = [target]
    else:
        records = await asyncio.get_running_loop().getaddrinfo(
            target.host, target.port, type=socket.SOCK_STREAM
        )
        candidates = list(dict.fromkeys(Endpoint(r[4][0], target.port) for r in records))
    if not candidates:
        raise OSError("name resolution returned no addresses")
    for candidate in candidates:
        ip = candidate.ip
        if not ip or not acceptable(ip) or candidate in blocked:
            raise Denied
        if not ip.is_global and candidate not in allowed:
            raise Denied
    return candidates
