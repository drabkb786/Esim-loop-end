import asyncio
import os
import socket
import ssl
import struct
import sys
import unittest
from unittest.mock import AsyncMock, patch

from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed, InvalidStatus

from esim_loop_end import ConfigError, Engine
from esim_loop_end.policy import Denied, Endpoint, resolve
from esim_loop_end.relay import close

from .support import echo, port
from .test_core import tcp
from .test_proxy import AuthLab
from .tls_lab import certificates


class Guards(AuthLab):
    async def test_mapped_private_and_dns_recheck(self):
        self.assertEqual(Endpoint("::ffff:127.0.0.1", 80), Endpoint("127.0.0.1", 80))
        dest = Endpoint("lab.invalid", 443)
        records = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 443))]
        loop = asyncio.get_running_loop()
        with patch.object(loop, "getaddrinfo", AsyncMock(return_value=records)):
            with self.assertRaises(Denied):
                await resolve(dest, frozenset([dest]), frozenset())
            ip = Endpoint("127.0.0.1", 443)
            with self.assertRaises(Denied):
                await resolve(dest, frozenset([dest, ip]), frozenset([ip]))

    async def test_rate_cap(self):
        p = port()
        engine = await self.run_engine("[limits]\nattempts_per_minute=1\n" + tcp(p, self.target))
        r, w = await self.connect(p)
        w.write(b"X")
        self.assertEqual(await asyncio.wait_for(r.read(1), 2), b"X")
        await close(w)
        r, _ = await self.connect(p)
        self.assertEqual(await asyncio.wait_for(r.read(), 2), b"")
        self.assertEqual(engine.stats["tcp"].rejected, 1)

    async def test_approved_probe(self):
        cfg = tcp(port(), self.target)
        with self.assertRaises(ConfigError):
            self.config(cfg + 'health_target="127.0.0.1:1"')
        settings = self.config(cfg + f'health_target="127.0.0.1:{self.target}"')
        engine = Engine(settings)
        with self.assertRaises(ValueError):
            await engine.probe("missing")
        self.assertGreater(await engine.probe("tcp"), 0)
        self.assertFalse(engine.servers)

    async def test_socks5_ipv6(self):
        if not socket.has_ipv6:
            self.skipTest("no IPv6")
        origin = await self.serve(echo, "::1")
        p = port()
        await self.run_engine(self.proxy("socks5", p, allow=[f"[::1]:{origin}"]))
        r, w = await self.socks(p)
        w.write(b"\x05\x01\x00\x04" + socket.inet_pton(socket.AF_INET6, "::1") +
                struct.pack("!H", origin))
        header = await asyncio.wait_for(r.readexactly(22), 2)
        self.assertEqual(header[:4], b"\x05\x00\x00\x04")
        w.write(b"IPv6")
        self.assertEqual(await asyncio.wait_for(r.readexactly(4), 2), b"IPv6")

    async def test_disabled_udp_and_bad_auth_method(self):
        p = port()
        await self.run_engine(self.proxy("socks5", p))
        r, w = await self.connect(p)
        w.write(b"\x05\x01\x00")
        self.assertEqual(await asyncio.wait_for(r.readexactly(2), 2), b"\x05\xff")
        r, w = await self.socks(p)
        w.write(b"\x05\x03\x00\x01" + bytes(6))
        self.assertEqual((await asyncio.wait_for(r.readexactly(10), 2))[1], 7)

    async def test_gateway_mutual_auth(self):
        certificates(self.root)
        p = port()
        cfg = tcp(p, self.target).replace('mode = "tcp"', 'mode = "tls_gateway"')
        cfg += 'cert="server.pem"\nkey="server.key"\nca="ca.pem"\n'
        engine = await self.run_engine(cfg)
        context = ssl.create_default_context(cafile=self.root / "ca.pem")
        context.maximum_version = ssl.TLSVersion.TLSv1_2
        with self.assertRaises((ssl.SSLError, ConnectionError)):
            await self.connect(p, ssl=context)
        self.assertEqual(engine.stats["tcp"].accepted, 0)

    async def test_websocket_framing_and_path(self):
        p = port()
        await self.run_engine(tcp(p, self.target).replace('mode = "tcp"', 'mode = "ws_gateway"'))
        uri = f"ws://127.0.0.1:{p}/ssh"
        with self.assertRaises(InvalidStatus):
            async with connect(uri + "?target=invalid", proxy=None):
                self.fail("unexpected handshake")
        async with connect(uri, proxy=None) as ws:
            await ws.send([b"one", b"two"])
            data = b""
            while len(data) < 6:
                data += await asyncio.wait_for(ws.recv(), 2)
            self.assertEqual(data, b"onetwo")
            await asyncio.wait_for(await ws.ping(), 2)
            await ws.send("text")
            with self.assertRaises(ConnectionClosed):
                await asyncio.wait_for(ws.recv(), 2)
            self.assertEqual(ws.close_code, 1003)
        async with connect(uri, proxy=None) as ws:
            await ws.send(b"a" * 65537)
            with self.assertRaises(ConnectionClosed):
                await asyncio.wait_for(ws.recv(), 2)
            self.assertEqual(ws.close_code, 1009)

    async def test_input_limits_and_handshake_deadline(self):
        p = port()
        cfg = "[limits]\nsetup_timeout=1\nhandshakes=1\n" + self.proxy("socks5", p)
        engine = await self.run_engine(cfg)
        stalled, _ = await self.connect(p)
        denied, _ = await self.connect(p)
        self.assertEqual(await asyncio.wait_for(denied.read(), 0.5), b"")
        self.assertEqual(await asyncio.wait_for(stalled.read(), 2), b"")
        self.assertEqual(engine.opening, 0)
        await self.socks(p)

    @unittest.skipUnless(os.name == "posix", "POSIX service signals")
    async def test_cli_lifecycle(self):
        p = port()
        self.config(tcp(p, self.target))
        args = [sys.executable, "-m", "esim_loop_end"]
        process = await asyncio.create_subprocess_exec(
            *args, "run", str(self.path), stdout=asyncio.subprocess.PIPE
        )
        try:
            self.assertIn(b"Ready", await asyncio.wait_for(process.stdout.readline(), 6))
            check = await asyncio.create_subprocess_exec(
                *args, "check", str(self.path), stdout=asyncio.subprocess.PIPE
            )
            out, _ = await asyncio.wait_for(check.communicate(), 6)
            self.assertIn(b"Valid", out)
            r, w = await self.connect(p)
            w.write(b"CLI")
            self.assertEqual(await asyncio.wait_for(r.readexactly(3), 3), b"CLI")
            await close(w)
        finally:
            if process.returncode is None:
                process.terminate()
            self.assertEqual(await asyncio.wait_for(process.wait(), 7), 0)
