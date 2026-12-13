import asyncio
import socket
import tempfile
import unittest
from pathlib import Path

from esim_loop_end import Engine, load
from esim_loop_end.relay import close


def port(host="127.0.0.1", udp=False):
    family = socket.AF_INET6 if ":" in host else socket.AF_INET
    with socket.socket(family, socket.SOCK_DGRAM if udp else socket.SOCK_STREAM) as sock:
        sock.bind((host, 0))
        return sock.getsockname()[1]


async def echo(reader, writer):
    try:
        while data := await reader.read(32768):
            writer.write(data)
            await writer.drain()
    finally:
        await close(writer)


class Lab(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root = Path(root.name)
        self.path = self.root / "lab.toml"
        self.target = await self.serve(echo)
        loop = asyncio.get_running_loop()
        old_handler = loop.get_exception_handler()

        def handler(event_loop, context):
            if (context.get("message") == "Error on transport creation for incoming connection"
                    and (isinstance(context.get("exception"), ConnectionResetError)
                         or getattr(context.get("exception"), "reason", None)
                         == "PEER_DID_NOT_RETURN_A_CERTIFICATE")):
                return
            if old_handler:
                old_handler(event_loop, context)
            else:
                event_loop.default_exception_handler(context)

        loop.set_exception_handler(handler)
        self.addCleanup(loop.set_exception_handler, old_handler)

    async def serve(self, callback, host="127.0.0.1", **kwargs):
        server = await asyncio.start_server(callback, host, 0, **kwargs)
        self.addAsyncCleanup(server.wait_closed)
        self.addCleanup(server.close)
        return server.sockets[0].getsockname()[1]

    def config(self, data):
        self.path.write_text(data, encoding="utf-8")
        return load(self.path)

    async def run_engine(self, data):
        engine = await Engine(self.config(data)).start()
        self.addAsyncCleanup(engine.stop)
        return engine

    async def connect(self, dest, host="127.0.0.1", **kwargs):
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(host, dest, **kwargs), 4
        )
        self.addAsyncCleanup(close, writer)
        return reader, writer
