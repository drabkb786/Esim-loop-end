import asyncio
import logging
import random
import secrets
import socket
import ssl
import time
from collections import deque
from dataclasses import asdict, dataclass
from typing import Any

import h11

from .policy import Denied, resolve
from .relay import close
from .ssh import Pool

log = logging.getLogger("esim_loop_end.recovery")


class Unavailable(ConnectionError):
    pass


class ProbeError(ConnectionError):
    pass


def classify(exc):
    if isinstance(exc, ssl.SSLCertVerificationError):
        return "certificate", True
    if isinstance(exc, ssl.SSLError) and not isinstance(exc, (ssl.SSLEOFError, ssl.SSLZeroReturnError)):
        return "tls-policy", True
    if isinstance(exc, (Denied, PermissionError, ValueError)):
        return "policy", True
    if type(exc).__module__.startswith("asyncssh"):
        import asyncssh

        if isinstance(exc, (asyncssh.HostKeyNotVerifiable, asyncssh.KeyExchangeFailed)):
            return "ssh-trust", True
        if isinstance(exc, asyncssh.PermissionDenied):
            return "ssh-auth", True
        if isinstance(exc, asyncssh.ChannelOpenError):
            return "channel", exc.code == asyncssh.OPEN_ADMINISTRATIVELY_PROHIBITED
        if isinstance(exc, asyncssh.ProtocolError):
            return "ssh-protocol", True
    if type(exc).__module__.startswith("websockets"):
        status = getattr(getattr(exc, "response", None), "status_code", None)
        if status is not None and 300 <= status < 500 and status not in (408, 429):
            return "gateway-policy", True
    if isinstance(exc, socket.gaierror):
        return "dns", False
    if isinstance(exc, TimeoutError):
        return "timeout", False
    if isinstance(exc, ProbeError):
        return "application", False
    return "transport", False


class RetryBudget:
    def __init__(self, options, clock=time.monotonic, uniform=random.uniform):
        self.opts = options
        self.clock = clock
        self.uniform = uniform
        self.times: deque[float] = deque()

    def reserve(self):
        now = self.clock()
        while self.times and self.times[0] <= now - self.opts.window:
            self.times.popleft()
        if len(self.times) >= self.opts.attempts:
            return max(0.001, self.times[0] + self.opts.window - now)
        self.times.append(now)
        return 0

    def delay(self, failures):
        ceiling = min(self.opts.max_delay, self.opts.base_delay * 2 ** min(32, max(0, failures - 1)))
        return self.uniform(ceiling / 2, ceiling)


@dataclass(frozen=True)
class Transition:
    time: float
    state: str
    endpoint: int
    reason: str


async def heartbeat(kind, target, stream):
    reader, writer = stream
    if kind == "echo":
        token = secrets.token_bytes(24)
        writer.write(token)
        await writer.drain()
        if await reader.readexactly(len(token)) != token:
            raise ProbeError
    elif kind == "http":
        client = h11.Connection(h11.CLIENT, max_incomplete_event_size=8192)
        request = h11.Request(method="HEAD", target="/", headers=[
            ("Host", target.authority), ("Connection", "close")
        ])
        writer.write(client.send(request) + client.send(h11.EndOfMessage()))
        await writer.drain()
        while True:
            event = client.next_event()
            if event is h11.NEED_DATA:
                client.receive_data(await reader.read(4096))
            elif isinstance(event, h11.Response):
                if event.status_code in (401, 403, 407):
                    raise Denied
                if not 200 <= event.status_code < 300:
                    raise ProbeError
                return
            elif not isinstance(event, h11.InformationalResponse):
                raise ProbeError


async def open_target(listener, target, bound, pool=None, *, supervised=False,
                      probe=False, backup=False):
    allowed = frozenset((target,)) if backup else listener.allowed
    addresses = await resolve(target, allowed, bound)
    for index, addr in enumerate(addresses):
        if pool:
            return await pool.open(addr, supervised=supervised, probe=probe)
        kwargs: dict[str, Any] = {}
        if listener.mode == "tls":
            kwargs.update(ssl=listener.context, server_hostname=target.host, ssl_shutdown_timeout=2)
        try:
            stream = await asyncio.open_connection(addr.host, addr.port, **kwargs)
        except OSError as exc:
            if isinstance(exc, ssl.SSLError) or index == len(addresses) - 1:
                raise
            continue
        try:
            stream[1].get_extra_info("socket").setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
        except BaseException:
            await close(stream[1])
            raise
        return stream


class Supervisor:
    def __init__(self, engine, listener):
        self.engine = engine
        self.listener = listener
        self.opts = engine.settings.recovery
        self.routes = (listener.route, *listener.backup_routes) if listener.route else ()
        self.targets = (listener.health_target, *listener.backup_targets)
        self.count = len(self.routes or self.targets)
        self.budget = RetryBudget(self.opts)
        self.history: deque[Transition] = deque(maxlen=128)
        self.state = "stopped"
        self.reason = "initial"
        self.index = 0
        self.generation = 0
        self.failures = self.consecutive = self.misses = self.passes = 0
        self.latency_ms = self.since = None
        self.retry_at = self.primary_at = self.check_at = 0.0
        self.online = True
        self.paused = False
        self.live = False
        self.reset = False
        self.fault = None
        self.wake = asyncio.Event()
        self.verdict = asyncio.Event()
        self.worker = self.attempt = None
        self.retiring = set()
        self.last_tick = time.monotonic()
        for name in self.routes:
            engine.pools[name].on_disconnect = self.disconnected

    @property
    def ready(self):
        return self.live and self.online and not self.paused and not self.reset and self.state == "ready"

    def snapshot(self):
        return {
            "state": self.state, "ready": self.ready, "endpoint": self.index,
            "generation": self.generation, "reason": self.reason,
            "latency_ms": self.latency_ms, "failures": self.failures,
            "misses": self.misses, "check": self.listener.health_check,
            "history": [asdict(item) for item in self.history],
        }

    def transition(self, state, reason):
        if (self.state, self.reason) == (state, reason) and self.history and self.history[-1].endpoint == self.index:
            return
        self.state, self.reason = state, reason
        self.history.append(Transition(time.time(), state, self.index, reason))
        self.engine.event(self.listener.name, f"{state} · endpoint {self.index} · {reason}")
        log.info("group=%s state=%s endpoint=%d reason=%s",
                 self.listener.name, state, self.index, reason)
        if state not in ("connecting", "checking"):
            self.verdict.set()

    def pool(self, index):
        return self.engine.pools[self.routes[index]] if self.routes else None

    def start(self):
        self.live = True
        self.transition("connecting", "startup")
        self.worker = asyncio.create_task(self.run(), name="route:" + self.listener.name)

    def interrupt(self):
        self.generation += 1
        self.wake.set()
        if self.attempt:
            self.attempt.cancel()

    def network_changed(self, online):
        if not self.live or self.state == "blocked":
            return
        self.online = online
        self.reset = True
        self.interrupt()

    def disconnected(self, pool):
        if self.live and pool is self.pool(self.index) and self.state in ("ready", "degraded"):
            self.report("ssh-lost", False)

    def report(self, reason, permanent):
        if not self.live or self.state == "blocked":
            return
        if permanent or not self.fault:
            self.fault = (reason, permanent)
        self.interrupt()
        self.transition("blocked" if permanent else "degraded", reason)

    async def open(self, listener, target):
        if not self.verdict.is_set():
            await self.verdict.wait()
        if not self.ready:
            raise Unavailable
        generation = self.generation
        pool = self.pool(self.index)
        backup = not pool and self.index != 0
        dest = self.targets[self.index] if backup else target
        try:
            stream = await open_target(listener, dest, self.engine.bound, pool,
                                       supervised=True, backup=backup)
        except Exception as exc:
            if generation == self.generation and not pool and not isinstance(exc, Denied):
                self.report(*classify(exc))
            raise
        if not self.ready or generation != self.generation:
            try:
                await close(stream[1])
            finally:
                if pool:
                    pool.release()
            raise Unavailable
        return stream, pool

    async def check(self, index):
        start = time.monotonic()
        pool = self.pool(index)
        target = self.targets[0 if pool else index]
        stream = None
        try:
            async with asyncio.timeout(self.opts.timeout):
                stream = await open_target(self.listener, target, self.engine.bound, pool,
                                           supervised=True, probe=True, backup=not pool and index > 0)
                if self.state == "connecting" and self.live and not self.reset:
                    self.transition("checking", self.listener.health_check)
                await heartbeat(self.listener.health_check, target, stream)
                return round((time.monotonic() - start) * 1000, 3)
        finally:
            if stream:
                try:
                    await close(stream[1])
                finally:
                    if pool:
                        pool.release(probe=True)

    def retire(self, index, *, drain=False):
        pool = self.pool(index)
        if not pool:
            return
        pool.on_disconnect = None
        replacement = Pool(pool.route, pool.limits)
        replacement.on_disconnect = self.disconnected
        self.engine.pools[pool.route.name] = replacement

        async def finish():
            try:
                if drain:
                    await pool.idle.wait()
            finally:
                await pool.stop()

        task = asyncio.create_task(finish())
        self.retiring.add(task)
        task.add_done_callback(self.retiring.discard)

    def fail(self, reason, permanent, now):
        self.generation += 1
        self.since = self.latency_ms = None
        self.misses = self.passes = 0
        self.retire(self.index, drain=permanent or reason in ("channel", "application", "dns"))
        if permanent:
            self.transition("blocked", reason)
            return
        self.failures += 1
        self.consecutive += 1
        if self.count > 1 and self.consecutive >= self.opts.fail_after:
            previous = self.index
            self.index = (self.index + 1) % self.count
            if previous:
                self.retire(0)
            else:
                self.primary_at = now + self.opts.cooldown
            self.consecutive = 0
        self.retry_at = now + self.budget.delay(self.failures)
        if self.index == 0:
            self.retry_at = max(self.retry_at, self.primary_at)
        self.transition("backoff", reason)

    async def test(self, index, *, initial=False, failback=False):
        if initial or failback:
            wait = self.budget.reserve()
            if wait:
                if failback:
                    self.primary_at = time.monotonic() + wait
                else:
                    self.retry_at = time.monotonic() + wait
                    self.transition("backoff", "budget")
                return
        if initial:
            self.transition("connecting", "attempt")
        generation = self.generation
        error = None
        self.attempt = asyncio.create_task(self.check(index))
        try:
            latency = await self.attempt
        except asyncio.CancelledError:
            if generation != self.generation:
                return
            raise
        except Exception as exc:
            error = classify(exc)
        finally:
            self.attempt = None
        if generation != self.generation or not self.live:
            return
        now = time.monotonic()
        if failback:
            if error:
                self.passes = 0
                self.retire(0)
                self.primary_at = now + self.opts.cooldown
                if error[1]:
                    self.fail(error[0], error[1], now)
                return
            self.passes += 1
            self.primary_at = now + self.opts.interval
            if self.passes < self.opts.failback_successes:
                return
            self.retire(self.index, drain=True)
            self.generation += 1
            self.index = self.passes = 0
            self.since = None
        self.check_at = now + self.opts.interval
        if error:
            self.since = None
            self.misses += 1
            if not initial and not error[1] and self.misses < self.opts.misses:
                self.transition("degraded", error[0])
                return
            self.fail(error[0], error[1], now)
            return
        if self.since is None:
            self.since = now
        if now - self.since >= self.opts.stable_after:
            self.failures = 0
        self.misses = self.consecutive = 0
        self.latency_ms = latency
        self.transition("ready", "verified")

    async def step(self):
        now = time.monotonic()
        self.last_tick = now
        if self.fault:
            fault, self.fault = self.fault, None
            self.fail(fault[0], fault[1], now)
        if self.state == "blocked":
            return 60
        if self.reset:
            self.reset = False
            self.since = self.latency_ms = None
            self.misses = self.passes = 0
            for index in range(len(self.routes)):
                self.retire(index, drain=True)
            self.retry_at = max(now, self.primary_at) if not self.index else now
            if self.paused:
                self.transition("waiting", "paused")
            else:
                self.transition("waiting" if not self.online else "connecting", "network-change")
        if not self.online or self.paused:
            return 60
        if self.state in ("ready", "degraded"):
            if now >= self.check_at:
                await self.test(self.index)
            elif self.index and self.ready and now >= self.primary_at:
                await self.test(0, failback=True)
            else:
                deadline = min(self.check_at, self.primary_at) if self.index and self.ready else self.check_at
                return deadline - now
        elif now < self.retry_at:
            return self.retry_at - now
        else:
            await self.test(self.index, initial=True)
        return 0

    async def run(self):
        while self.live:
            self.wake.clear()
            delay = await self.step()
            if delay > 0:
                try:
                    await asyncio.wait_for(self.wake.wait(), min(delay, 1.0))
                except TimeoutError:
                    continue

    async def halt(self):
        self.live = False
        self.interrupt()
        self.transition("draining", "stop")
        if self.worker:
            await asyncio.gather(self.worker, return_exceptions=True)

    async def finish(self):
        if self.retiring:
            await asyncio.gather(*self.retiring, return_exceptions=True)
        self.transition("stopped", "stop")
