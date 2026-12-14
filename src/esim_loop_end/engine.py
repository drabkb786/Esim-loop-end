import asyncio
import ipaddress
import logging
import secrets
import time
from collections import deque
from typing import Any

from . import http, socks
from .datagrams import DatagramHub
from .network import monitor
from .ownership import InstanceLock
from .policy import Denied
from .recovery import Supervisor, heartbeat, open_target
from .relay import Stats, close, relay
from .ssh import Pool
from .websocket import gateway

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
        self.started = False

    def promote(self):
        if not self.ready:
            self.ready = True
            self.engine.opening -= 1
            self.setup.reschedule(None)

    async def dial(self, target):
        listener = self.listener
        group = self.engine.supervisors.get(listener.name)
        if group:
            self.upstream, self.pool = await group.open(listener, target)
            return
        pool = self.engine.pools.get(listener.route)
        self.upstream = await open_target(listener, target, self.engine.bound, pool)
        self.pool = pool

    async def forward(self):
        self.promote()
        await relay(self.client, self.upstream, self.stats, self.limits)

    def release_unstarted(self, task):
        if task.cancelled() and not self.started:
            self.engine.opening -= 1
            self.client[1].close()

    async def run(self):
        self.started = True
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
    def __init__(self, settings, *, reserved=(), managed=False, on_event=None):
        self.settings = settings
        self.lock = InstanceLock(settings.path)
        self.pools = {r.name: Pool(r, settings.limits) for r in settings.routes}
        self.managed = managed
        self.on_event = on_event
        self.clients = {}
        self.endpoints = {}
        self.paused = set()
        self.bound = frozenset(configured.bind for configured in settings.listeners).union(reserved)
        self.stats = {configured.name: Stats() for configured in settings.listeners}
        self.tasks = set()
        self.servers = []
        self.hubs = []
        self.udp_count = 0
        self.udp_hubs = set()
        self.supervisors = {}
        self.groups = []
        self.network_task = None
        self.observation = None
        self.opening = 0
        self.attempts: deque[float] = deque()
        self.running = False

    @property
    def healthy(self):
        if not self.running or (self.network_task and self.network_task.done()):
            return False
        now = time.monotonic()
        return all(not group.worker.done() and now - group.last_tick <
                   self.settings.recovery.timeout + 10 for group in self.groups)

    def status(self):
        return {
            "live": self.healthy,
            "ready": self.healthy and all(group.ready for group in self.groups),
            "groups": {g.listener.name: g.snapshot() for g in self.groups},
        }

    def supervise(self):
        grouped = {}
        for listener in self.settings.listeners:
            if not listener.recover:
                continue
            key = (listener.route, None if listener.route else listener.name)
            if key not in grouped:
                group = Supervisor(self, listener)
                grouped[key] = group
                self.groups.append(group)
                group.start()
            self.supervisors[listener.name] = grouped[key]
        if self.groups:
            self.network_task = asyncio.create_task(monitor(self), name="network-monitor")

    def network_changed(self, available=True, *, external_only=False):
        if not self.running:
            return
        for group in self.groups:
            endpoints = ([self.pools[n].route.server for n in group.routes]
                         if group.routes else group.targets)
            if external_only and all(e.ip and e.ip.is_loopback for e in endpoints):
                continue
            group.network_changed(available)
        for hub in tuple(self.udp_hubs):
            hub.invalidate()

    def admit(self, listener, peer):
        limits = self.settings.limits
        now = asyncio.get_running_loop().time()
        while self.attempts and self.attempts[0] <= now - 60:
            self.attempts.popleft()
        if (not self.running or listener.name in self.paused or not peer or len(self.tasks) >= limits.clients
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
        session = Session(self, listener, (reader, writer))
        task = asyncio.create_task(session.run())
        task.add_done_callback(session.release_unstarted)
        self.track(listener, task)

    def event(self, name, action):
        if self.on_event:
            self.on_event(name, action)

    def track(self, listener, task):
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)
        if self.managed:
            uid = secrets.token_hex(6)
            self.clients[uid] = (listener.name, task, time.monotonic())
            self.event(listener.name, "client connected")

            def forget(_):
                self.clients.pop(uid, None)
                self.event(listener.name, "client closed")

            task.add_done_callback(forget)

    async def disconnect(self, names):
        tasks = [task for name, task, _ in self.clients.values() if name in names]
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    async def bind(self, listener):
        if listener.mode == "udp":
            endpoint = await DatagramHub(self, listener).start()
            self.hubs.append(endpoint)
        else:
            if listener.mode in ("ws_gateway", "wss_gateway"):
                endpoint = await gateway(self, listener)
            else:
                kwargs: dict[str, Any] = {}
                if listener.mode in ("https", "tls_gateway"):
                    kwargs.update(ssl=listener.context,
                                  ssl_handshake_timeout=self.settings.limits.setup_timeout,
                                  ssl_shutdown_timeout=2)
                endpoint = await asyncio.start_server(
                    lambda r, w: self.accept(listener, r, w),
                    listener.bind.host, listener.bind.port, start_serving=False, **kwargs,
                )
            self.servers.append(endpoint)
        self.endpoints[listener.name] = endpoint
        return endpoint

    async def set_listener(self, listener, enabled):
        name = listener.name
        if not self.managed or not self.running or (name in self.endpoints) == enabled:
            raise ValueError("invalid listener state")
        group = self.supervisors.get(name)
        if enabled:
            endpoint = await self.bind(listener)
            try:
                if listener.mode != "udp":
                    await endpoint.start_serving()
            except BaseException:
                endpoint.close()
                self.endpoints.pop(name)
                self.servers.remove(endpoint)
                await endpoint.wait_closed()
                raise
            self.paused.discard(name)
            if group and group.paused:
                group.paused = False
                group.network_changed(group.online)
        else:
            self.paused.add(name)
            endpoint = self.endpoints.pop(name)
            if listener.mode == "udp":
                self.hubs.remove(endpoint)
                await endpoint.stop()
            else:
                self.servers.remove(endpoint)
                endpoint.close()
                await self.disconnect({name})
                await endpoint.wait_closed()
            if group and not any(n in self.endpoints for n, g in self.supervisors.items() if g is group):
                group.paused = True
                group.network_changed(group.online)
            if listener.route and not group and not any(
                configured.route == listener.route and configured.name in self.endpoints for configured in self.settings.listeners
            ):
                await self.pools[listener.route].stop()
        self.event(name, "listener started" if enabled else "listener stopped")

    async def restart_route(self, name):
        members = {configured.name for configured in self.settings.listeners if configured.route == name and configured.name in self.endpoints}
        if not self.managed or not members:
            raise ValueError("inactive route")
        group = self.supervisors.get(next(iter(members)))
        if group and group.state == "blocked":
            raise ValueError("blocked route")
        self.paused.update(members)
        try:
            await self.disconnect(members)
            if group:
                group.network_changed(group.online)
            else:
                await self.pools[name].stop()
        finally:
            self.paused.difference_update(members)
        self.event(name, "route reset")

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
                await heartbeat(listener.health_check, listener.health_target, session.upstream)
            return (loop.time() - start) * 1000
        finally:
            await close(session.upstream and session.upstream[1])
            if session.pool:
                session.pool.release()

    async def start(self):
        if self.running or self.lock.fd is not None:
            raise RuntimeError("already started")
        if not self.managed:
            self.lock.acquire()
        try:
            for listener in self.settings.listeners:
                await self.bind(listener)
            for server in self.servers:
                await server.start_serving()
            self.running = True
            self.supervise()
            return self
        except BaseException:
            await self.stop()
            raise

    async def stop(self):
        self.running = False
        for server in self.servers:
            server.close()
        try:
            if self.network_task:
                self.network_task.cancel()
                await asyncio.gather(self.network_task, return_exceptions=True)
                self.network_task = None
            await asyncio.gather(*(group.halt() for group in self.groups))
            for hub in self.hubs:
                await hub.stop()
            self.hubs.clear()
            if self.tasks:
                _, pending = await asyncio.wait(self.tasks, timeout=self.settings.limits.drain_timeout)
                for task in pending:
                    task.cancel()
                await asyncio.gather(*pending, return_exceptions=True)
            await asyncio.gather(*(group.finish() for group in self.groups))
            self.groups.clear()
            self.supervisors.clear()
            await asyncio.gather(*(pool.stop() for pool in self.pools.values()))
            await asyncio.gather(*(server.wait_closed() for server in self.servers))
        finally:
            self.endpoints.clear()
            self.paused.clear()
            self.servers.clear()
            self.attempts.clear()
            self.lock.release()

    async def __aenter__(self):
        return await self.start()

    async def __aexit__(self, *exc):
        await self.stop()
