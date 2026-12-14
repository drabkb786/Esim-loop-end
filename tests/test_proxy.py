import asyncio
import base64
import os
import secrets
import shutil
import socket
import struct
import unittest
from unittest.mock import patch

from esim_loop_end import ConfigError
from esim_loop_end.relay import close

from .support import Lab, port


class AuthLab(Lab):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.secret = secrets.token_hex(12).encode()
        env = patch.dict(os.environ, {"LAB_PASSWORD": self.secret.decode()})
        env.start()
        self.addCleanup(env.stop)
        self.basic = b"Proxy-Authorization: Basic " + base64.b64encode(b"lab:" + self.secret)
        self.addr = f"127.0.0.1:{self.target}".encode()

    def proxy(self, mode, local, extra="", allow=None):
        auth = "" if mode == "socks4" else 'user="lab"\npassword_env="LAB_PASSWORD"'
        targets = allow or [self.addr.decode()]
        return f"""
[[listeners]]
name="{mode}"
bind="127.0.0.1:{local}"
mode="{mode}"
allow={targets!r}
{auth}
{extra}
"""

    async def socks(self, p, password=None):
        r, w = await self.connect(p)
        w.write(b"\x05\x01\x02")
        self.assertEqual(await asyncio.wait_for(r.readexactly(2), 2), b"\x05\x02")
        value = self.secret if password is None else password
        w.write(b"\x01\x03lab" + bytes([len(value)]) + value)
        status = await asyncio.wait_for(r.readexactly(2), 2)
        self.assertEqual(status, b"\x01\x00" if password is None else b"\x01\x01")
        return r, w


class Proxy(AuthLab):
    @unittest.skipUnless(shutil.which("curl"), "curl required")
    async def test_curl_interop(self):
        async def origin(reader, writer):
            await reader.readuntil(b"\r\n\r\n")
            writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: 3\r\n\r\nyes")
            await close(writer)

        server = await self.serve(origin)
        addr = f"127.0.0.1:{server}"
        a, b = port(), port()
        await self.run_engine(self.proxy("http", a, allow=[addr]) +
                              self.proxy("socks5", b, allow=[addr]))
        for mode, proxy in (("http", a), ("socks5h", b)):
            process = await asyncio.create_subprocess_exec(
                shutil.which("curl"), "--disable", "--config", "-", "--noproxy", "",
                "--proxy", f"{mode}://127.0.0.1:{proxy}", "--max-time", "3",
                "--silent", "--fail", f"http://{addr}/local",
                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            )
            result, _ = await process.communicate(b'proxy-user = "lab:' + self.secret + b'"\n')
            self.assertEqual(process.returncode, 0)
            self.assertEqual(result, b"yes")

    async def test_connect_pending_bytes_and_denials(self):
        p, dead = port(), port()
        addr = f"127.0.0.1:{dead}".encode()
        await self.run_engine(self.proxy("http", p, allow=[self.addr.decode(), addr.decode()]))
        for dest, auth, code in [
            (self.addr, b"", 407), (b"127.0.0.1:1", self.basic, 403),
            (addr, self.basic, 502), (self.addr, self.basic, 200),
        ]:
            r, w = await self.connect(p)
            w.write(b"CONNECT " + dest + b" HTTP/1.1\r\nHost: " + dest +
                    b"\r\n" + auth + b"\r\n\r\nxyz")
            header = await asyncio.wait_for(r.readuntil(b"\r\n\r\n"), 2)
            self.assertEqual(int(header.split()[1]), code)
            if code == 200:
                self.assertEqual(await asyncio.wait_for(r.readexactly(3), 2), b"xyz")
            await close(w)

    async def test_http_body_and_hop_headers(self):
        seen = []

        async def origin(reader, writer):
            head = await reader.readuntil(b"\r\n\r\n")
            body = await reader.readuntil(b"0\r\n\r\n") if b"chunked" in head else b""
            seen.append((head, body))
            writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n"
                         b"Connection: X-Hidden\r\nX-Hidden: value\r\n\r\nok")
            await close(writer)

        upstream = await self.serve(origin)
        p = port()
        addr = f"127.0.0.1:{upstream}"
        engine = await self.run_engine(self.proxy("http", p, allow=[addr]))
        for method in ["GET", "POST"]:
            r, w = await self.connect(p)
            msg = (f"{method} http://{addr}/abc?q=1 HTTP/1.1\r\nHost: {addr}\r\n"
                   "Connection: X-Secret\r\nX-Secret: remove\r\n").encode() + self.basic
            if method == "POST":
                msg += b"\r\nTransfer-Encoding: chunked\r\n\r\n3\r\nabc\r\n0\r\n\r\n"
            else:
                msg += b"\r\n\r\n"
            w.write(msg)
            result = await asyncio.wait_for(r.read(), 2)
            self.assertTrue(result.endswith(b"\r\n\r\nok"), result)
            self.assertNotIn(b"x-hidden", result.lower())
            self.assertIn(b" /abc?q=1 HTTP/1.1", seen[-1][0])
            self.assertNotIn(b"proxy-authorization", seen[-1][0].lower())
            self.assertNotIn(b"x-secret", seen[-1][0].lower())
        self.assertIn(b"abc", seen[-1][1])
        self.assertEqual(engine.stats["http"].uploaded, 3)

    async def test_http_conflicts_and_missing_secret(self):
        p = port()
        config = self.proxy("http", p)
        with self.assertRaises(ConfigError):
            self.config(config.replace("LAB_PASSWORD", "UNSET_LAB_REF"))
        self.assertNotIn(self.secret.decode(), repr(self.config(config)))
        await self.run_engine(config)
        for header in [b"Host: other.example", b"Host: " + self.addr +
                       b"\r\nTransfer-Encoding: chunked\r\nContent-Length: 0"]:
            r, w = await self.connect(p)
            w.write(b"POST http://" + self.addr + b"/ HTTP/1.1\r\n" +
                    self.basic + b"\r\n" + header + b"\r\n\r\n")
            self.assertIn(b" 400 ", await asyncio.wait_for(r.readline(), 2))

    async def test_socks4_split_and_denied(self):
        p = port()
        await self.run_engine(self.proxy("socks4", p))
        for cmd, status in [(1, 90), (2, 91)]:
            r, w = await self.connect(p)
            w.write(bytes([4, cmd]))
            await w.drain()
            w.write(struct.pack("!H", self.target) + socket.inet_aton("127.0.0.1") + b"a\0")
            self.assertEqual((await asyncio.wait_for(r.readexactly(8), 2))[1], status)
            if cmd == 1:
                w.write(b"test")
                self.assertEqual(await asyncio.wait_for(r.readexactly(4), 2), b"test")
            await close(w)

    async def test_socks5_domain_and_ip(self):
        p = port()
        allow = [self.addr.decode(), f"localhost:{self.target}", f"[::1]:{self.target}"]
        await self.run_engine(self.proxy("socks5", p, allow=allow))
        await self.socks(p, b"invalid")
        for addr in [b"\x01\x7f\0\0\x01", b"\x03\x09localhost"]:
            r, w = await self.socks(p)
            w.write(b"\x05\x01\x00" + addr + struct.pack("!H", self.target))
            self.assertEqual((await asyncio.wait_for(r.readexactly(10), 3))[:2], b"\x05\x00")
            w.write(b"hello")
            self.assertEqual(await asyncio.wait_for(r.readexactly(5), 2), b"hello")
            await close(w)
        r, w = await self.socks(p)
        w.write(b"\x05\x01\x00\x01\x7f\0\0\x01\x00\x01")
        self.assertEqual((await r.readexactly(10))[1], 2)

    async def test_idle_udp_control_releases_listener(self):
        p = port()
        config = "[limits]\nudp_idle=1\n" + self.proxy("socks5", p, "udp=true")
        engine = await self.run_engine(config)
        reader, writer = await self.socks(p)
        writer.write(b"\x05\x03\x00\x01" + bytes(6))
        response = await asyncio.wait_for(reader.readexactly(10), 2)
        self.assertEqual(response[:2], b"\x05\x00")
        self.assertEqual(await asyncio.wait_for(reader.read(1), 3), b"")
        self.assertFalse(engine.udp_hubs)
        self.assertEqual(engine.udp_count, 0)

    async def test_udp_fixed_and_association(self):
        loop = asyncio.get_running_loop()

        class Echo(asyncio.DatagramProtocol):
            def datagram_received(self, data, addr):
                server.sendto(data, addr)

        server, _ = await loop.create_datagram_endpoint(Echo, local_addr=("127.0.0.1", 0))
        self.addCleanup(server.close)
        udp = server.get_extra_info("sockname")[1]
        fixed = port(udp=True)
        p = port()
        config = self.proxy("socks5", p, "udp=true", [f"127.0.0.1:{udp}"])
        config += f"""
[[listeners]]
name="udp"
mode="udp"
bind="127.0.0.1:{fixed}"
target="127.0.0.1:{udp}"
"""
        engine = await self.run_engine(config)
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setblocking(False)
        self.addCleanup(sock.close)
        await loop.sock_sendto(sock, b"test", ("127.0.0.1", fixed))
        self.assertEqual(await asyncio.wait_for(loop.sock_recv(sock, 200), 2), b"test")
        reader, control = await self.socks(p)
        control.write(b"\x05\x03\x00\x01" + bytes(6))
        response = await asyncio.wait_for(reader.readexactly(10), 2)
        self.assertEqual(response[:2], b"\x05\x00")
        relay = ("127.0.0.1", int.from_bytes(response[-2:], "big"))
        frame = b"\x00\x00\x00\x01\x7f\0\0\x01" + struct.pack("!H", udp) + b"data"
        await loop.sock_sendto(sock, frame, relay)
        self.assertEqual(await asyncio.wait_for(loop.sock_recv(sock, 128), 2), frame)
        await loop.sock_sendto(sock, b"\0\0\1" + frame[3:], relay)
        other = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.addCleanup(other.close)
        other.sendto(frame, relay)
        with self.assertRaises(TimeoutError):
            await asyncio.wait_for(loop.sock_recv(sock, 128), 0.15)
        self.assertGreaterEqual(engine.stats["socks5"].rejected, 2)
        self.assertEqual(engine.udp_count, 2)
        await close(control)
        await asyncio.sleep(0.1)
        self.assertEqual(engine.udp_count, 1)
        await engine.stop()
        self.assertEqual(engine.udp_count, 0)
