import asyncio
from contextlib import suppress

from esim_loop_end.relay import close

from .support import port
from .test_core import tcp

FAST = """
[limits]
drain_timeout=1
attempts_per_minute=1000
[recovery]
interval=0.10
timeout=0.30
base_delay=0.10
max_delay=0.20
cooldown=0.30
fail_after=2
failback_successes=2
window=1
attempts=20
stable_after=0.3
misses=2
"""


def managed(local, remote, backup=None, tls=False, check="echo"):
    cfg = tcp(local, remote) + f'recover=true\nhealth_check="{check}"\n'
    if backup:
        cfg += f'backup_targets=["127.0.0.1:{backup}"]\n'
    if tls:
        cfg = cfg.replace('mode = "tcp"', 'mode = "tls"') + 'ca="ca.pem"\n'
    return FAST + cfg


async def until(predicate, timeout=5):
    async with asyncio.timeout(timeout):
        while not predicate():
            await asyncio.sleep(0.01)


class Origin:
    def __init__(self):
        self.port = port()
        self.server = None
        self.writers = set()
        self.silent = False
        self.uploads = []
        self.hold = None
        self.accepted = 0
        self.delay = 0

    async def start(self, context=None):
        self.server = await asyncio.start_server(self.handle, "127.0.0.1", self.port, ssl=context)
        return self

    async def handle(self, reader, writer):
        self.writers.add(writer)
        self.accepted += 1
        try:
            with suppress(ConnectionError, OSError):
                while data := await reader.read(32768):
                    if data.startswith(b"record-"):
                        self.uploads.append(data)
                        if data == self.hold:
                            continue
                    if not self.silent:
                        if self.delay:
                            await asyncio.sleep(self.delay)
                        writer.write(data)
                        await writer.drain()
        finally:
            await close(writer)
            self.writers.discard(writer)

    async def drop(self):
        for writer in tuple(self.writers):
            writer.transport.abort()

    async def stop(self):
        if self.server:
            self.server.close()
            await self.drop()
            await self.server.wait_closed()
            self.server = None


async def exchange(local, data=b"fresh"):
    r, w = await asyncio.open_connection("127.0.0.1", local)
    try:
        w.write(data)
        await w.drain()
        result = await asyncio.wait_for(r.readexactly(len(data)), 3)
        if result != data:
            raise AssertionError("wrong echo")
    finally:
        await close(w)
