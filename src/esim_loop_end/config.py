import ipaddress
import math
import os
import re
import ssl
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from .policy import Endpoint, acceptable


class ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class Limits:
    clients: int = 128
    handshakes: int = 16
    attempts_per_minute: int = 120
    setup_timeout: int = 15
    idle_timeout: int = 300
    drain_timeout: int = 5
    udp_mappings: int = 256
    udp_idle: int = 60


@dataclass(frozen=True)
class Recovery:
    interval: float = 30
    timeout: float = 5
    misses: int = 3
    base_delay: float = 1
    max_delay: float = 60
    stable_after: float = 60
    attempts: int = 6
    window: float = 60
    fail_after: int = 2
    cooldown: float = 60
    failback_successes: int = 2
    poll_interval: float = 5
    debounce: float = 2
    watchdog_timeout: float = 30
    restart_limit: int = 5
    restart_window: float = 120


@dataclass(frozen=True)
class Listener:
    name: str
    mode: str
    bind: Endpoint
    target: Endpoint | None
    allowed: frozenset[Endpoint]
    route: str | None = None
    user: str = ""
    password: bytes = field(default=b"", repr=False)
    udp: bool = False
    context: ssl.SSLContext | None = field(default=None, repr=False)
    sources: tuple = ()
    health_target: Endpoint | None = None
    recover: bool = False
    health_check: str = "connect"
    backup_routes: tuple[str, ...] = ()
    backup_targets: tuple[Endpoint, ...] = ()


@dataclass(frozen=True)
class Route:
    name: str
    mode: str
    server: Endpoint
    user: str
    alias: str
    identity: object = field(repr=False)
    keys: tuple = field(repr=False)
    channels: int = 32
    context: ssl.SSLContext | None = field(default=None, repr=False)


@dataclass(frozen=True)
class Settings:
    path: Path
    limits: Limits
    listeners: tuple[Listener, ...]
    routes: tuple[Route, ...]
    revision: int
    recovery: Recovery = Recovery()


def table(data, allowed):
    if type(data) is not dict or data.keys() - set(allowed.split()):
        raise ConfigError("invalid table or unknown setting")


def integer(value, maximum=65535):
    if type(value) is not int or not 1 <= value <= maximum:
        raise ConfigError("expected positive integer within configured bounds")
    return value


def recovery_options(data):
    table(data, " ".join(Recovery.__annotations__))
    for key, value in data.items():
        if Recovery.__annotations__[key] is int:
            integer(value, 4096)
        elif (type(value) not in (int, float) or not 0.05 <= value <= 86400
              or not math.isfinite(value)):
            raise ConfigError("recovery durations must be finite seconds in [0.05, 86400]")
    opts = Recovery(**data)
    if opts.base_delay > opts.max_delay or opts.watchdog_timeout < 2:
        raise ConfigError("invalid retry or watchdog timing")
    return opts


def name(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", value):
        raise ConfigError("invalid name")
    return value


def source_file(base, value, private=False):
    if not isinstance(value, str) or not value:
        raise ConfigError("missing file path")
    path = (base / value).resolve(strict=True)
    if not path.is_file() or (private and os.name != "nt" and path.stat().st_mode & 0o077):
        raise ConfigError("private keys must be private files (mode 0600)")
    return str(path)


def tls_context(base, data, server=False, mutual=False):
    ca = source_file(base, data["ca"]) if "ca" in data else None
    if server:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        if mutual:
            if not ca:
                raise ConfigError("gateway requires a dedicated client CA")
            context.load_verify_locations(cafile=ca)
            context.verify_mode = ssl.CERT_REQUIRED
    else:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.verify_flags |= ssl.VERIFY_X509_STRICT
        if ca:
            context.load_verify_locations(cafile=ca)
        else:
            context.load_default_certs(ssl.Purpose.SERVER_AUTH)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.maximum_version = ssl.TLSVersion.TLSv1_3
    if server or mutual or "cert" in data or "key" in data:
        context.load_cert_chain(
            source_file(base, data["cert"]), source_file(base, data["key"], True),
            password=lambda: b"",
        )
    return context


def require_ws():
    try:
        from websockets.asyncio import client, server
    except ImportError as exc:
        raise ConfigError("install the ws extra") from exc
    if not (callable(client.connect) and callable(server.serve)):
        raise ConfigError("WebSocket support unavailable")


def route(base, data):
    mode = data["mode"]
    if mode not in ("ssh", "ssh_tls", "ssh_ws", "ssh_wss"):
        raise ConfigError("invalid SSH mode")
    secure = mode in ("ssh_tls", "ssh_wss")
    table(data, "name mode server user alias identity known_hosts channels" +
          (" cert key ca" if secure else ""))
    server = Endpoint.parse(data["server"])
    if mode == "ssh_ws" and not (server.ip and server.ip.is_loopback):
        raise ConfigError("plain WS requires a loopback address")
    if server.ip and not acceptable(server.ip):
        raise ConfigError("prohibited SSH address")
    if mode in ("ssh_ws", "ssh_wss"):
        require_ws()
    try:
        import asyncssh
    except ImportError as exc:
        raise ConfigError("install the ssh extra") from exc
    alias = name(data["alias"]).lower()
    try:
        identity = asyncssh.read_private_key(source_file(base, data["identity"], True))
        trust = asyncssh.read_known_hosts(source_file(base, data["known_hosts"]))
        trusted, _, revoked, *_ = trust.match(alias, "", None)
    except (ValueError, OSError) as exc:
        raise ConfigError("cannot load SSH identity or trust file") from exc
    if identity.get_algorithm() == "ssh-dss":
        raise ConfigError("DSA identities are unsupported")
    keys = tuple(key for key in trusted if key not in revoked and key.get_algorithm() != "ssh-dss")
    if not keys:
        raise ConfigError("no trusted SSH key for route alias")
    return Route(name(data["name"]), mode, server, name(data["user"]), alias, identity,
                 keys, integer(data.get("channels", 32), 1024),
                 tls_context(base, data, mutual=True) if secure else None)


def listener(base, data, routes):
    mode = data["mode"]
    gateway = mode in ("tls_gateway", "ws_gateway", "wss_gateway")
    dynamic = mode in ("http", "https", "socks4", "socks5")
    if not (gateway or dynamic or mode in ("tcp", "tls", "udp")):
        raise ConfigError("unknown listener mode")
    fields = "name mode bind"
    fields += " allow" if dynamic else " target"
    if not gateway and mode != "udp":
        fields += " health_target recover health_check backup_routes backup_targets"
    if not gateway and mode not in ("tls", "udp"):
        fields += " route"
    if mode in ("http", "https", "socks5"):
        fields += " user password_env"
    if mode == "socks5":
        fields += " udp"
    if mode in ("tls", "tls_gateway", "wss_gateway"):
        fields += " cert key ca"
    if mode == "https":
        fields += " cert key"
    if gateway:
        fields += " sources"
    table(data, fields)
    bind = Endpoint.parse(data["bind"])
    if not bind.ip or not acceptable(bind.ip):
        raise ConfigError("bind must be a specific local IP")
    if not bind.ip.is_loopback and mode not in ("tls_gateway", "wss_gateway"):
        raise ConfigError("use loopback for local listeners")
    raw_sources = data.get("sources", [f"{bind.host}/{bind.ip.max_prefixlen}"])
    if type(raw_sources) is not list or not raw_sources:
        raise ConfigError("source networks required")
    sources = tuple(ipaddress.ip_network(net) for net in raw_sources)
    if not bind.ip.is_loopback and ("sources" not in data or any(n.prefixlen == 0 for n in sources)):
        raise ConfigError("remote gateways require specific source networks")
    target = None if dynamic else Endpoint.parse(data["target"])
    raw = data.get("allow", [])
    if type(raw) is not list:
        raise ConfigError("allow must be an array")
    allowed = frozenset(Endpoint.parse(t) for t in raw) if dynamic else frozenset([target])
    if not allowed or any(t.ip and not acceptable(t.ip) for t in allowed):
        raise ConfigError("empty or prohibited destination policy")
    if gateway and not (target and target.ip and target.ip.is_loopback):
        raise ConfigError("gateway target must be a fixed loopback SSH service")
    if mode in ("ws_gateway", "wss_gateway"):
        require_ws()
    probe = Endpoint.parse(data["health_target"]) if "health_target" in data else None
    if probe is not None and probe not in allowed:
        raise ConfigError("health target outside destination policy")
    selected = data.get("route")
    if selected is not None and selected not in routes:
        raise ConfigError("unknown route")
    recover = data.get("recover", False)
    check = data.get("health_check", "connect")
    if type(recover) is not bool or check not in ("connect", "echo", "http"):
        raise ConfigError("invalid recovery setting")
    if not recover and data.keys() & {"backup_routes", "backup_targets", "health_check"}:
        raise ConfigError("health checks and backups require recover=true")
    if recover and ((dynamic and not selected) or not (probe or target)):
        raise ConfigError("dynamic recovery needs an SSH route and an approved health target")
    backups, targets = data.get("backup_routes", []), data.get("backup_targets", [])
    if type(backups) is not list or type(targets) is not list:
        raise ConfigError("backups must be arrays")
    backups = tuple(name(n) for n in backups)
    targets = tuple(Endpoint.parse(n) for n in targets)
    if ((backups and not selected) or (targets and selected) or selected in backups
            or target in targets or len(set(backups)) != len(backups)
            or len(set(targets)) != len(targets) or len(backups) + len(targets) > 8
            or any(n not in routes for n in backups)
            or any(t.ip and not acceptable(t.ip) for t in targets)):
        raise ConfigError("invalid or incompatible backup endpoint")
    if recover and not probe:
        probe = target
    udp = data.get("udp", False)
    if type(udp) is not bool or (udp and selected):
        raise ConfigError("UDP requires an explicit direct listener")
    user, password = "", b""
    if mode in ("http", "https", "socks5"):
        user = name(data["user"])
        ref = name(data["password_env"])
        password = os.environ.get(ref, "").encode()
        if not 16 <= len(password) <= 255:
            raise ConfigError("missing password or invalid length (16-255 bytes)")
    context = None
    if mode in ("tls", "https", "tls_gateway", "wss_gateway"):
        context = tls_context(base, data, server=mode != "tls", mutual=gateway)
    return Listener(name(data["name"]), mode, bind, target, allowed, selected, user,
                    password, udp, context, sources, probe, recover, check, backups, targets)


def load(filename: str | Path, *, document=None) -> Settings:
    try:
        path = Path(filename).resolve()
        data = tomllib.loads(path.read_text(encoding="utf-8") if document is None else document)
        table(data, "revision limits listeners routes recovery")
        recovery = recovery_options(data.get("recovery", {}))
        opts = data.get("limits", {})
        table(opts, " ".join(Limits.__annotations__))
        limits = Limits(**{key: integer(value) for key, value in opts.items()})
        if type(data.get("routes", [])) is not list or type(data["listeners"]) is not list:
            raise ConfigError("listeners and routes must be arrays of tables")
        routes = tuple(route(path.parent, d) for d in data.get("routes", []))
        names = {r.name for r in routes}
        listeners = tuple(listener(path.parent, d, names) for d in data["listeners"])
        if not listeners or len(names) != len(routes) or len({configured.name for configured in listeners}) != len(listeners):
            raise ConfigError("listeners required and names must be unique")
        bound = frozenset(configured.bind for configured in listeners)
        if len(bound) != len(listeners) or any(configured.allowed & bound for configured in listeners):
            raise ConfigError("duplicate bind or self-forwarding policy")
        modes = {r.name: r.mode for r in routes}
        owners: dict[str, str] = {}
        managed: dict[str, tuple] = {}
        for item in listeners:
            if bound.intersection(item.backup_targets):
                raise ConfigError("backup points to a listener")
            if not item.route:
                continue
            for server in (item.route, *item.backup_routes):
                if (modes[server] != modes[item.route]
                        or owners.setdefault(server, item.route) != item.route):
                    raise ConfigError("backup route must be exclusive and match transport mode")
            profile = (item.recover, item.health_target if item.recover else None,
                       item.health_check, item.backup_routes)
            if managed.setdefault(item.route, profile) != profile:
                raise ConfigError("shared routes require identical supervision")
        if any(r.server in bound for r in routes):
            raise ConfigError("SSH route points to local listener")
        return Settings(path, limits, listeners, routes, integer(data.get("revision", 1), 2**63-1), recovery)
    except ConfigError:
        raise
    except (OSError, KeyError, TypeError, ValueError, AttributeError) as exc:
        raise ConfigError("invalid configuration, address or credential file") from exc
