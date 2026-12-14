import asyncio
import socket
from contextlib import suppress

from .relay import Stats, close, relay
from .websocket import bridge, open_ws


async def connected_pair():
    loop = asyncio.get_running_loop()
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.setblocking(False)
        client = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        client.setblocking(False)
        try:
            await loop.sock_connect(client, listener.getsockname())
            peer, remote = await loop.sock_accept(listener)
            if remote != client.getsockname():
                peer.close()
                raise OSError("invalid local bridge peer")
            return client, peer
        except BaseException:
            client.close()
            raise


class Pool:
    def __init__(self, route, limits):
        self.route = route
        self.limits = limits
        self.lock = asyncio.Lock()
        self.connection = None
        self.bridge_task = None
        self.active = 0
        self.probes = 0
        self.established = 0
        self.on_disconnect = None
        self.watcher = None
        self.idle = asyncio.Event()
        self.idle.set()

    async def wrap(self, stream, ws, outer):
        try:
            if ws is not None:
                await bridge(ws, stream, Stats())
            else:
                await relay(stream, outer, Stats(), self.limits)
        finally:
            try:
                await close(stream[1], outer and outer[1])
            finally:
                if ws is not None:
                    await ws.close()

    async def socket(self):
        r = self.route
        outer = ws = client = peer = stream = None
        try:
            if r.mode == "ssh_tls":
                outer = await asyncio.open_connection(
                    r.server.host, r.server.port, ssl=r.context, server_hostname=r.server.host,
                    ssl_handshake_timeout=self.limits.setup_timeout, ssl_shutdown_timeout=2,
                )
                outer[1].get_extra_info("socket").setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
            else:
                ws = await open_ws(r, self.limits.setup_timeout)
            client, peer = await connected_pair()
            stream = await asyncio.open_connection(sock=peer)
            self.bridge_task = asyncio.create_task(self.wrap(stream, ws, outer))
            return client
        except BaseException:
            if peer:
                peer.close()
            if client:
                client.close()
            if outer:
                await close(outer[1])
            if ws is not None:
                await ws.close()
            raise

    async def connect(self):
        import asyncssh

        r = self.route
        opts = {"username": r.user, "config": None, "client_keys": [r.identity],
                    "known_hosts": (list(r.keys), [], []), "host_key_alias": r.alias,
                    "agent_path": None, "preferred_auth": "publickey", "agent_forwarding": False,
                    "keepalive_interval": 30, "keepalive_count_max": 3,
                    "login_timeout": self.limits.setup_timeout}
        if r.mode == "ssh":
            return await asyncssh.connect(r.server.host, r.server.port, **opts)
        sock = await self.socket()
        try:
            return await asyncssh.connect(sock=sock, **opts)
        except BaseException:
            sock.close()
            await self.stop()
            raise

    async def watch(self, connection):
        await connection.wait_closed()
        if self.on_disconnect and self.connection is connection:
            self.on_disconnect(self)

    async def open(self, addr, *, supervised=False, probe=False):
        async with self.lock:
            if probe and self.probes:
                raise ConnectionError("SSH health channel in use")
            if not probe and self.active >= self.route.channels:
                raise ConnectionError("SSH channel capacity reached")
            if not self.connection or self.connection.is_closed():
                if supervised and not probe:
                    raise ConnectionError("supervisor must establish SSH first")
                await self.stop()
                self.connection = await self.connect()
                if self.on_disconnect:
                    self.watcher = asyncio.create_task(self.watch(self.connection))
                self.established += 1
            if probe:
                self.probes += 1
            else:
                self.active += 1
            self.idle.clear()
            conn = self.connection
        try:
            return await conn.open_connection(addr.host, addr.port, encoding=None)
        except BaseException:
            self.release(probe=probe)
            raise

    def release(self, *, probe=False):
        if probe:
            self.probes -= 1
        else:
            self.active -= 1
        if not self.active and not self.probes:
            self.idle.set()

    async def stop(self):
        if self.watcher:
            watcher, self.watcher = self.watcher, None
            watcher.cancel()
            await asyncio.gather(watcher, return_exceptions=True)
        if self.connection:
            self.connection.close()
            with suppress(Exception):
                async with asyncio.timeout(2):
                    await self.connection.wait_closed()
            self.connection = None
        if self.bridge_task:
            self.bridge_task.cancel()
            await asyncio.gather(self.bridge_task, return_exceptions=True)
            self.bridge_task = None
