import asyncio
import time
from collections import Counter, deque
from dataclasses import asdict
from typing import TypedDict

import psutil

from .cellular import modem
from .config import ConfigError
from .engine import Engine
from .network import snapshot
from .ownership import InstanceLock
from .policy import Endpoint
from .revisions import Revisions, tunables
from .watchdog import notify


class SystemStatus(TypedDict):
    cpu: float | None
    rss: int | None
    network: bool | None
    changes: int


class Manager:
    def __init__(self, path, port, modem_index=None):
        self.storage = Revisions(path)
        self.lock = InstanceLock(self.storage.path)
        self.reserved = Endpoint("127.0.0.1", port)
        self.modem_index = modem_index
        self.engine = None
        self.busy = asyncio.Lock()
        self.events: deque[dict[str, str | float]] = deque(maxlen=128)
        self.rates: deque[list[int]] = deque(maxlen=60)
        self.radio = {"status": "disabled" if modem_index is None else "pending"}
        self.system: SystemStatus = {"cpu": None, "rss": None, "network": None, "changes": 0}
        self.background = []
        self.pending = set()
        self.started = None
        self.generation = 0
        self.previous = None
        self.stats = {}
        for route in self.storage.settings.routes:
            if route.server == self.reserved or (route.server.ip is None and route.server.port == port):
                raise ConfigError("management port conflicts with SSH server")
        for item in self.storage.settings.listeners:
            if self.reserved in (item.bind, *item.allowed, *item.backup_targets):
                raise ConfigError("management endpoint conflicts with data configuration")

    def record(self, source, message):
        self.events.append({"at": time.time(), "source": source, "message": message})

    async def start(self):
        self.lock.acquire()
        try:
            await self.boot()
            self.background.append(asyncio.create_task(self.sample()))
            if self.modem_index is not None:
                self.background.append(asyncio.create_task(self.radio_loop()))
        except BaseException:
            await self.close()
            raise

    async def boot(self):
        if self.engine:
            raise ValueError
        self.storage.verify()
        engine = Engine(self.storage.settings, reserved=(self.reserved,),
                        managed=True, on_event=self.record)
        await engine.start()
        self.engine = engine
        self.stats = engine.stats
        self.started = time.monotonic()
        self.rates.clear()
        self.previous = (self.started, 0, 0)
        self.record("engine", "started")

    async def halt(self):
        if not self.engine:
            raise ValueError
        await self.engine.stop()
        self.engine = None
        self.started = self.previous = None
        self.record("engine", "stopped")

    async def close(self):
        for job in self.background:
            job.cancel()
        try:
            await asyncio.gather(*self.background, *tuple(self.pending), return_exceptions=True)
            if self.engine:
                await self.halt()
        finally:
            self.lock.release()

    async def radio_loop(self):
        while True:
            self.radio = await asyncio.to_thread(modem, self.modem_index)
            await asyncio.sleep(30)

    def totals(self):
        return (sum(s.uploaded for s in self.stats.values()),
                sum(s.downloaded for s in self.stats.values()))

    async def sample(self):
        process = psutil.Process()
        process.cpu_percent()
        before = None
        tick = 0
        while True:
            try:
                self.system["cpu"] = process.cpu_percent() if tick else None
                self.system["rss"] = process.memory_info().rss
            except (psutil.Error, OSError):
                self.system["cpu"] = None
                self.system["rss"] = None
            monitored = self.engine and self.engine.network_task
            if monitored or tick % 5 == 0:
                try:
                    if self.engine and self.engine.network_task:
                        net = self.engine.observation
                    else:
                        net = await asyncio.to_thread(snapshot)
                except (psutil.Error, OSError, ValueError):
                    net = None
                self.system["network"] = net.available if net else None
                if net:
                    if before and net != before:
                        self.record("network", "interface, route or DNS changed")
                        self.system["changes"] += 1
                    before = net
            if self.previous:
                now = time.monotonic()
                last, sent, received = self.previous
                up, down = self.totals()
                elapsed = now - last
                if elapsed >= 1:
                    self.rates.append([round(time.time()), round((up-sent)/elapsed),
                                       round((down-received)/elapsed)])
                    self.previous = (now, up, down)
            tick += 1
            await asyncio.sleep(2)

    def clients(self):
        if self.engine:
            yield from self.engine.clients.items()
            for hub in self.engine.hubs:
                for flow in hub.flows.values():
                    yield flow.uid, (hub.listener.name, flow, flow.started)

    def status(self):
        engine = self.engine
        settings = self.storage.settings
        now = time.monotonic()
        sessions = [{"id": uid, "listener": name, "age": int(now - start)}
                    for uid, (name, _, start) in self.clients()]
        counts = Counter(c["listener"] for c in sessions)
        listeners, routes = [], []
        for item in settings.listeners:
            on = bool(engine and item.name in engine.endpoints)
            group = engine.supervisors.get(item.name) if engine else None
            state = group.state if group else "listening"
            ready = on and (not group or group.ready)
            secure = item.context is not None
            tls = None
            if secure and on:
                if item.mode == "tls":
                    tls = "verified" if ready and group else "verification required"
                else:
                    tls = "mTLS" if item.mode.endswith("_gateway") else "TLS listener"
            metrics = asdict(self.stats[item.name]) if item.name in self.stats else {}
            listeners.append({"name": item.name, "mode": item.mode, "bind": item.bind.authority,
                                  "enabled": on, "state": state if on else "stopped", "tls": tls,
                                  "clients": counts[item.name], "route": item.route,
                                  "latency": group.latency_ms if ready and group else None, **metrics})
        for route in settings.routes:
            pool = engine.pools[route.name] if engine else None
            connected = bool(pool and pool.connection and not pool.connection.is_closed())
            active = any(configured["enabled"] and configured["route"] == route.name for configured in listeners)
            routes.append({"name": route.name, "mode": route.mode, "connected": connected, "active": active,
                               "channels": pool.active if pool else 0, "capacity": route.channels,
                               "tls": "verified" if connected and route.context else None})
        uploaded, downloaded = self.totals()
        groups = engine.status()["groups"] if engine else {}
        return {"running": bool(engine and engine.running), "busy": self.busy.locked(),
                    "live": bool(engine and engine.healthy), "revision": settings.revision,
                    "generation": self.generation, "uptime": int(now-self.started) if self.started else 0,
                    "clients": sessions, "uploaded": uploaded, "downloaded": downloaded,
                    "system": self.system, "radio": self.radio, "rates": list(self.rates),
                    "listeners": listeners, "routes": routes, "events": list(self.events), "groups": groups}

    async def change(self, body):
        if self.busy.locked():
            raise ValueError
        async with self.busy:
            if body.get("generation") != self.generation:
                raise ValueError
            action, key = body.get("action"), body.get("id")
            if action == "preview":
                return await self.configure(body, preview=True)
            if body.get("confirm") != action:
                raise ValueError
            self.generation += 1
            if action in ("start", "restart", "stop"):
                if action != "start":
                    await self.halt()
                if action != "stop":
                    await self.boot()
            elif action == "backup":
                await asyncio.to_thread(self.storage.save)
                self.record("config", "backup created")
            elif action == "apply":
                return await self.configure(body, preview=False)
            elif not self.engine:
                raise ValueError
            elif action == "disconnect":
                client = dict(self.clients()).get(key)
                if not client:
                    raise ValueError
                obj = client[1]
                if isinstance(obj, asyncio.Task):
                    obj.cancel()
                    await asyncio.gather(obj, return_exceptions=True)
                else:
                    obj.close()
                self.record(client[0], "client disconnected by operator")
            elif action == "route":
                await self.engine.restart_route(key)
            elif action in ("enable", "disable", "rebind"):
                listener = next((configured for configured in self.engine.settings.listeners if configured.name == key), None)
                if not listener:
                    raise ValueError
                if action != "enable":
                    await self.engine.set_listener(listener, False)
                if action != "disable":
                    await self.engine.set_listener(listener, True)
            else:
                raise ValueError
            return {"ok": True}

    async def configure(self, body, preview):
        candidate = await asyncio.to_thread(self.storage.candidate, body.get("changes", {}),
                                            body.get("restore"))
        if preview:
            return {"options": tunables(candidate[0]), "digest": candidate[2],
                        "revision": candidate[0].revision}
        new = await asyncio.to_thread(self.storage.apply, candidate, body.get("digest"))
        engine = self.engine
        if engine:
            engine.settings = new
            for pool in engine.pools.values():
                pool.limits = new.limits
            for group in engine.groups:
                group.opts = group.budget.opts = new.recovery
                group.wake.set()
        self.record("config", f"applied revision {new.revision}")
        return {"ok": True}

    async def watchdog(self, stop):
        notify("READY=1")
        try:
            while not stop.is_set():
                if any(t.done() for t in self.background) or (
                    self.engine and not self.busy.locked() and not self.engine.healthy
                ):
                    raise RuntimeError("management background task stopped")
                notify("WATCHDOG=1")
                try:
                    await asyncio.wait_for(stop.wait(), 2)
                except TimeoutError:
                    continue
        finally:
            notify("STOPPING=1")
