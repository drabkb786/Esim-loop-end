import asyncio
import ipaddress
import secrets
import time

from .policy import Denied, Endpoint, resolve
from .socks import pack_address, parse_address, reply

MAX_DATAGRAM = 65507


class Mapping(asyncio.DatagramProtocol):
    def __init__(self, owner, key, target):
        self.owner = owner
        self.uid = secrets.token_hex(6) if owner.engine.managed else None
        self.started = time.monotonic()
        self.key = key
        self.header = b""
        if owner.controlled:
            self.header = bytes(3) + pack_address(target.host, target.port)
        self.timer = None
        self.transport = None

    def connection_made(self, transport):
        self.transport = transport

    def touch(self):
        if self.timer:
            self.timer.cancel()
        self.timer = asyncio.get_running_loop().call_later(self.owner.limits.udp_idle, self.close)

    def datagram_received(self, data, addr):
        if self.owner.flows.get(self.key) is not self or len(data) + len(self.header) > MAX_DATAGRAM:
            return
        self.owner.transport.sendto(self.header + data, self.key[0])
        self.owner.stats.downloaded += len(data)
        self.touch()

    def close(self):
        if self.timer:
            self.timer.cancel()
        if self.owner.flows.get(self.key) is self:
            del self.owner.flows[self.key]
            self.owner.engine.udp_count -= 1
        if self.transport:
            self.transport.close()

    def error_received(self, exc):
        self.close()


class DatagramHub(asyncio.DatagramProtocol):
    def __init__(self, engine, listener, peer=None):
        self.engine = engine
        self.listener = listener
        self.stats = engine.stats[listener.name]
        self.peer = peer
        self.controlled = peer is not None
        self.queue: asyncio.Queue[tuple[tuple, bytes]] = asyncio.Queue(32)
        self.flows = {}
        self.transport = None
        self.worker = None
        self.generation = 0

    @property
    def limits(self):
        return self.engine.settings.limits

    async def start(self):
        bind = self.listener.bind
        local = (bind.host, 0 if self.controlled else bind.port)
        self.transport, _ = await asyncio.get_running_loop().create_datagram_endpoint(
            lambda: self, local_addr=local, family=bind.family
        )
        self.engine.udp_hubs.add(self)
        self.worker = asyncio.create_task(self.run())
        return self

    def datagram_received(self, data, addr):
        if not self.engine.running or self.queue.full() or len(data) > MAX_DATAGRAM:
            self.stats.rejected += 1
            return
        if self.controlled:
            if addr[0] != self.peer[0] or (self.peer[1] and addr[1] != self.peer[1]):
                self.stats.rejected += 1
                return
        elif not any(ipaddress.ip_address(addr[0]) in net for net in self.listener.sources):
            self.stats.rejected += 1
            return
        self.queue.put_nowait((addr, data))

    async def run(self):
        while True:
            addr, data = await self.queue.get()
            try:
                async with asyncio.timeout(self.limits.setup_timeout):
                    await self.send(addr, data)
            except (Denied, ValueError):
                self.stats.rejected += 1
            except (OSError, OverflowError):
                self.stats.errors += 1
            finally:
                self.queue.task_done()

    async def send(self, addr, data):
        if self.controlled:
            if data[:3] != bytes(3) or (self.peer[1] and self.peer[1] != addr[1]):
                raise Denied
            host, port, data = parse_address(data[3:])
            target = Endpoint(host, port)
        else:
            target = self.listener.target
        key = (addr, target)
        mapping = self.flows.get(key)
        if not mapping:
            if self.engine.udp_count >= self.limits.udp_mappings:
                raise Denied
            if not self.controlled and not self.engine.admit(self.listener, addr):
                return
            generation = self.generation
            self.engine.udp_count += 1
            try:
                dest = (await resolve(target, self.listener.allowed, self.engine.bound))[0]
                mapping = Mapping(self, key, dest)
                await asyncio.get_running_loop().create_datagram_endpoint(
                    lambda: mapping, remote_addr=(dest.host, dest.port), family=dest.family
                )
            except BaseException:
                self.engine.udp_count -= 1
                raise
            if self.generation != generation:
                mapping.close()
                self.engine.udp_count -= 1
                return
            self.flows[key] = mapping
            if self.controlled and not self.peer[1]:
                self.peer = addr[:2]
        if mapping.transport is None:
            mapping.close()
            raise ConnectionError("UDP mapping unavailable")
        mapping.touch()
        mapping.transport.sendto(data)
        self.stats.uploaded += len(data)

    def invalidate(self):
        self.generation += 1
        for flow in list(self.flows.values()):
            flow.close()
        while not self.queue.empty():
            self.queue.get_nowait()
            self.queue.task_done()

    async def stop(self):
        self.engine.udp_hubs.discard(self)
        if self.transport:
            self.transport.close()
        if self.worker:
            self.worker.cancel()
            await asyncio.gather(self.worker, return_exceptions=True)
        for flow in list(self.flows.values()):
            flow.close()


async def associate(session, host, port):
    reader, writer = session.client
    peer = writer.get_extra_info("peername")[0]
    ip = ipaddress.ip_address(host)
    if not ip.is_unspecified and str(ip) != peer:
        raise Denied
    hub = DatagramHub(session.engine, session.listener, (peer, port))
    try:
        await hub.start()
        if hub.transport is None:
            raise ConnectionError("UDP listener unavailable")
        addr = hub.transport.get_extra_info("sockname")
        await reply(writer, b"\x05\x00\x00" + pack_address(*addr[:2]))
        session.promote()
        while True:
            try:
                await asyncio.wait_for(reader.read(1), hub.limits.udp_idle)
                break
            except TimeoutError:
                if not hub.flows:
                    break
    finally:
        await hub.stop()
