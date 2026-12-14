import asyncio
import os
import ssl
from unittest.mock import patch

from .support import echo, port
from .test_core import tcp
from .test_proxy import AuthLab
from .tls_lab import certificates, server_context


class TLS(AuthLab):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        certificates(self.root)

    async def test_fixed_tls_versions(self):
        for version in (ssl.TLSVersion.TLSv1_2, ssl.TLSVersion.TLSv1_3):
            target = await self.serve(echo, ssl=server_context(self.root, version=version))
            p = port()
            config = tcp(p, target).replace('mode = "tcp"', 'mode = "tls"\nca = "ca.pem"')
            engine = await self.run_engine("[limits]\ndrain_timeout=1\n" + config)
            r, w = await self.connect(p)
            w.write(b"encrypted")
            self.assertEqual(await asyncio.wait_for(r.readexactly(9), 2), b"encrypted")
            w.close()
            await engine.stop()

    async def test_half_close_allows_late_reply_then_bounds_tls_drain(self):
        async def late(reader, writer):
            try:
                data = await reader.readexactly(4)
                await asyncio.sleep(0.08)
                writer.write(data)
                await writer.drain()
                await reader.read()
            finally:
                writer.close()
                await writer.wait_closed()

        target = await self.serve(late, ssl=server_context(self.root))
        p = port()
        config = tcp(p, target).replace('mode = "tcp"', 'mode = "tls"\nca = "ca.pem"')
        engine = await self.run_engine("[limits]\ndrain_timeout=1\n" + config)
        reader, writer = await self.connect(p)
        writer.write(b"late")
        writer.write_eof()
        self.assertEqual(await asyncio.wait_for(reader.read(), 3), b"late")
        self.assertEqual(engine.stats["tcp"].drain_expired, 1)
        self.assertEqual(engine.stats["tcp"].errors, 0)

    async def test_ambient_key_log_is_ignored(self):
        output = self.root / "keylog"
        config = tcp(port(), self.target).replace('mode = "tcp"', 'mode = "tls"\nca = "ca.pem"')
        with patch.dict(os.environ, SSLKEYLOGFILE=str(output)):
            ctx = self.config(config).listeners[0].context
        self.assertIsNone(ctx.keylog_filename)
        self.assertFalse(output.exists())
        self.assertTrue(ctx.check_hostname)
        self.assertEqual(ctx.verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(ctx.verify_flags & ssl.VERIFY_X509_STRICT)

    async def test_trust_failure(self):
        for label, ca in [("wrong", "ca"), ("expired", "ca"), ("server", "other")]:
            upstream = await self.serve(echo, ssl=server_context(self.root, label))
            p = port()
            cfg = tcp(p, upstream).replace('mode = "tcp"', f'mode = "tls"\nca = "{ca}.pem"')
            engine = await self.run_engine(cfg)
            r, _ = await self.connect(p)
            self.assertEqual(await asyncio.wait_for(r.read(1), 2), b"")
            self.assertEqual(engine.stats["tcp"].errors, 1)
            await engine.stop()

    async def test_connect_destination_tls_and_https_proxy(self):
        origin = await self.serve(echo, ssl=server_context(self.root))
        ctx = ssl.create_default_context(cafile=self.root / "ca.pem")
        addr = f"127.0.0.1:{origin}"
        for mode in ["http", "https"]:
            p = port()
            cfg = 'cert="server.pem"\nkey="server.key"' if mode == "https" else ""
            engine = await self.run_engine(self.proxy(mode, p, cfg, [addr]))
            r, w = await self.connect(p, ssl=ctx if mode == "https" else None)
            w.write(f"CONNECT {addr} HTTP/1.1\r\nHost: {addr}\r\n".encode()
                    + self.basic + b"\r\n\r\n")
            self.assertIn(b" 200 ", await asyncio.wait_for(r.readuntil(b"\r\n\r\n"), 2))
            await w.start_tls(ctx, server_hostname="127.0.0.1", ssl_handshake_timeout=2)
            w.write(b"through")
            self.assertEqual(await asyncio.wait_for(r.readexactly(7), 3), b"through")
            w.close()
            await engine.stop()
