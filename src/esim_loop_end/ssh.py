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
        self.established = 0

    async def wrap(self, stream, ws, outer):
        try:
            if ws is not None:
                await bridge(ws, stream, Stats())
            else:
                await relay(stream, outer, Stats(), self.limits)
        finally:
            await close(stream[1])
            if outer:
                await close(outer[1])
            if ws is not None:
                await ws.close()

    async def socket(self):
        r = self.route
        outer = ws = client = peer = stream = None
        try:
            if r.mode == "ssh_tls":
                outer = await asyncio.open_connection(
                    r.server.host, r.server.port, ssl=r.context, server_hostname=r.server.host,
                    ssl_handshake_timeout=self.limits.setup_timeout,
                )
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
        opts = dict(username=r.user, config=None, client_keys=[r.identity],
                    known_hosts=(list(r.keys), [], []), host_key_alias=r.alias,
                    agent_path=None, preferred_auth="publickey", agent_forwarding=False,
                    keepalive_interval=30, keepalive_count_max=3,
                    login_timeout=self.limits.setup_timeout)
        if r.mode == "ssh":
            return await asyncssh.connect(r.server.host, r.server.port, **opts)
        sock = await self.socket()
        try:
            return await asyncssh.connect(sock=sock, **opts)
        except BaseException:
            sock.close()
            await self.stop()
            raise

    async def open(self, addr):
        async with self.lock:
            if self.active >= self.route.channels:
                raise ConnectionError("SSH channel capacity reached")
            if not self.connection or self.connection.is_closed():
                await self.stop()
                self.connection = await self.connect()
                self.established += 1
            self.active += 1
            conn = self.connection
        try:
            return await conn.open_connection(addr.host, addr.port, encoding=None)
        except BaseException:
            self.release()
            raise

    def release(self):
        self.active -= 1

    async def stop(self):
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
