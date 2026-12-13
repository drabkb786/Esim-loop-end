import asyncio
import ipaddress
import logging
import socket
from collections import deque

from . import http, socks
from .datagrams import DatagramHub
from .ssh import Pool
from .websocket import gateway
from .ownership import InstanceLock
from .policy import Denied, resolve
from .relay import Stats, close, relay

log = logging.getLogger("esim_loop_end")


class Session:
    def __init__(self, engine, listener, client):
        self.engine = engine
        self.listener = listener
        self.client = client
        self.stats = engine.stats[listener.name]
        self.limits = engine.settings.limits
        self.setup = asyncio.timeout(self.limits.setup_timeout)
        self.upstream = None
        self.pool = None
        self.ready = False

    def promote(self):
        if not self.ready:
            self.ready = True
            self.engine.opening -= 1
            self.setup.reschedule(None)

    async def dial(self, target):
        listener = self.listener
        candidates = await resolve(target, listener.allowed, self.engine.bound)
        for index, addr in enumerate(candidates):
            try:
                if listener.route:
                    pool = self.engine.pools[listener.route]
                    self.upstream = await pool.open(addr)
                    self.pool = pool
                    return
                kwargs = {}
                if listener.mode == "tls":
                    kwargs.update(ssl=listener.context, server_hostname=target.host)
                self.upstream = await asyncio.open_connection(addr.host, addr.port, **kwargs)
                self.upstream[1].get_extra_info("socket").setsockopt(
                    socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1
                )
                return
            except OSError:
                if listener.route or listener.mode == "tls" or self.upstream or index == len(candidates) - 1:
                    raise

    async def forward(self):
        self.promote()
        await relay(self.client, self.upstream, self.stats, self.limits)

    async def run(self):
        try:
            async with self.setup:
                if self.listener.mode in ("http", "https"):
                    return await http.serve(self)
                if self.listener.mode == "socks4":
                    return await socks.serve4(self)
                if self.listener.mode == "socks5":
                    return await socks.serve5(self)
                await self.dial(self.listener.target)
                await self.forward()
        except Denied:
            self.stats.rejected += 1
        except Exception as exc:
            self.stats.errors += 1
            log.debug("session %s failed (%s)", self.listener.name, type(exc).__name__)
        finally:
            if not self.ready:
                self.engine.opening -= 1
            try:
                await asyncio.gather(close(self.client[1]), close(self.upstream and self.upstream[1]))
            finally:
                if self.pool:
                    self.pool.release()


class Engine:
    def __init__(self, settings):
        self.settings = settings
        self.lock = InstanceLock(settings.path)
        self.pools = {r.name: Pool(r, settings.limits) for r in settings.routes}
        self.bound = frozenset(l.bind for l in settings.listeners)
        self.stats = {l.name: Stats() for l in settings.listeners}
        self.tasks = set()
        self.servers = []
        self.hubs = []
        self.udp_count = 0
        self.opening = 0
        self.attempts = deque()
        self.running = False

    def admit(self, listener, peer):
        limits = self.settings.limits
        now = asyncio.get_running_loop().time()
        while self.attempts and self.attempts[0] <= now - 60:
            self.attempts.popleft()
        if (not self.running or not peer or len(self.tasks) >= limits.clients
                or self.opening >= limits.handshakes
                or len(self.attempts) >= limits.attempts_per_minute
                or not any(ipaddress.ip_address(peer[0]) in net for net in listener.sources)):
            self.stats[listener.name].rejected += 1
            return False
        self.attempts.append(now)
        self.stats[listener.name].accepted += 1
        return True

    def accept(self, listener, reader, writer):
        if not self.admit(listener, writer.get_extra_info("peername")):
            writer.close()
            return
        self.opening += 1
        task = asyncio.create_task(Session(self, listener, (reader, writer)).run())
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)

    async def probe(self, name):
        listener = next((item for item in self.settings.listeners if item.name == name), None)
        if not listener or not listener.health_target:
            raise ValueError("missing approved health target")
        loop = asyncio.get_running_loop()
        start = loop.time()
        session = Session(self, listener, None)
        try:
            async with session.setup:
                await session.dial(listener.health_target)
            return (loop.time() - start) * 1000
        finally:
            await close(session.upstream and session.upstream[1])
            if session.pool:
                session.pool.release()

    async def start(self):
        if self.lock.fd is not None:
            raise RuntimeError("already started")
        self.lock.acquire()
        try:
            for listener in self.settings.listeners:
                if listener.mode in ("ws_gateway", "wss_gateway"):
                    self.servers.append(await gateway(self, listener))
                    continue
                if listener.mode == "udp":
                    self.hubs.append(await DatagramHub(self, listener).start())
                    continue
                kwargs = {}
                if listener.mode in ("https", "tls_gateway"):
                    kwargs.update(ssl=listener.context,
                                  ssl_handshake_timeout=self.settings.limits.setup_timeout,
                                  ssl_shutdown_timeout=2)
                server = await asyncio.start_server(
                    lambda r, w, l=listener: self.accept(l, r, w),
                    listener.bind.host, listener.bind.port, start_serving=False, **kwargs,
                )
                self.servers.append(server)
            for server in self.servers:
                await server.start_serving()
            self.running = True
            return self
        except BaseException:
            await self.stop()
            raise

    async def stop(self):
        self.running = False
        for server in self.servers:
            server.close()
        try:
            for hub in self.hubs:
                await hub.stop()
            self.hubs.clear()
            if self.tasks:
                _, pending = await asyncio.wait(self.tasks, timeout=self.settings.limits.drain_timeout)
                for task in pending:
                    task.cancel()
                await asyncio.gather(*pending, return_exceptions=True)
            await asyncio.gather(*(pool.stop() for pool in self.pools.values()))
            await asyncio.gather(*(server.wait_closed() for server in self.servers))
        finally:
            self.servers.clear()
            self.attempts.clear()
            self.lock.release()

    async def __aenter__(self):
        return await self.start()

    async def __aexit__(self, *exc):
        await self.stop()
