import asyncio
import json
import os
import socket
import sys
import time
import unittest
from unittest.mock import patch

from esim_loop_end import ConfigError, Engine
from esim_loop_end.config import Recovery
from esim_loop_end.network import Debounce, NetworkState, snapshot
from esim_loop_end.recovery import RetryBudget
from esim_loop_end.relay import close
from esim_loop_end.watchdog import keep_alive, notify

from .recovery_lab import Origin, exchange, managed, until
from .support import Lab, port
from .tls_lab import certificates, server_context


class Timing(unittest.TestCase):
    def test_jitter_bounds_and_ten_minute_outage(self):
        now = 0
        low = RetryBudget(Recovery(), lambda: now, lambda left, right: left)
        high = RetryBudget(Recovery(), lambda: now, lambda left, right: right)
        self.assertEqual([high.delay(i) for i in (1, 2, 3, 100000)], [1, 2, 4, 60])
        self.assertEqual([low.delay(i) for i in (1, 4, 500)], [0.5, 4, 30])
        stamps = []
        for now in range(600):
            if low.reserve() == 0:
                stamps.append(now)
        self.assertEqual(len(stamps), 60)
        self.assertTrue(all(sum(t <= x < t + 60 for x in stamps) <= 6 for t in stamps))

    def test_network_debounce_and_privacy(self):
        d = Debounce(2)
        a, b, c = [NetworkState(True, bytes([v])) for v in range(3)]
        self.assertTrue(d.update(a, 0))
        self.assertFalse(d.update(b, 1))
        self.assertFalse(d.update(c, 2))
        self.assertFalse(d.update(c, 3))
        self.assertTrue(d.update(c, 4))
        self.assertFalse(d.update(c, 6))
        self.assertEqual(len(snapshot().fingerprint), 32)


class RecoveryLab(Lab):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.p = port()
        self.origin = Origin()
        self.other = Origin()
        self.addAsyncCleanup(self.origin.stop)
        self.addAsyncCleanup(self.other.stop)

    async def test_reset_and_no_replay(self):
        certificates(self.root)
        for secure in (False, True):
            ctx = server_context(self.root) if secure else None
            await self.origin.start(ctx)
            engine = await self.run_engine(managed(self.p, self.origin.port, tls=secure))
            group = engine.groups[0]
            await until(lambda group=group: group.ready)
            r, w = await self.connect(self.p)
            msg = b"record-before" + bytes([secure])
            w.write(msg)
            self.assertEqual(await asyncio.wait_for(r.readexactly(len(msg)), 2), msg)
            await self.origin.stop()
            self.assertEqual(await asyncio.wait_for(r.read(1), 2), b"")
            await until(lambda group=group: group.state == "backoff")
            self.assertTrue(engine.healthy)
            self.assertFalse(engine.status()["ready"])
            await self.origin.start(ctx)
            await until(lambda group=group: group.ready)
            await exchange(self.p)
            self.assertEqual(self.origin.uploads.count(msg), 1)
            await close(w)
            await asyncio.wait_for(engine.stop(), 5)
            await asyncio.wait_for(self.origin.stop(), 5)

    async def test_healthy_port_with_silent_replies(self):
        await self.origin.start()
        engine = await self.run_engine(managed(self.p, self.origin.port))
        group = engine.groups[0]
        await until(lambda: group.ready)
        self.origin.silent = True
        await until(lambda: group.state == "degraded")
        self.assertTrue(engine.healthy)
        self.assertFalse(group.ready)
        await until(lambda: group.failures > 0)
        self.origin.silent = False
        await until(lambda: group.ready)
        await exchange(self.p)
        self.assertIn("timeout", {t.reason for t in group.history})

    async def test_backup_return_does_not_drop_existing_client(self):
        await self.other.start()
        engine = await self.run_engine(managed(self.p, self.origin.port, self.other.port))
        group = engine.groups[0]
        await until(lambda: group.ready and group.index == 1)
        r, w = await self.connect(self.p)
        w.write(b"record-backup")
        self.assertEqual(await asyncio.wait_for(r.readexactly(13), 2), b"record-backup")
        await self.origin.start()
        await until(lambda: group.ready and group.index == 0)
        await exchange(self.p, b"record-primary")
        w.write(b"record-still-backup")
        self.assertEqual(await asyncio.wait_for(r.readexactly(19), 2), b"record-still-backup")
        self.assertEqual(self.origin.uploads, [b"record-primary"])
        self.assertEqual(self.other.uploads, [b"record-backup", b"record-still-backup"])
        await close(w)
        await self.origin.stop()
        await self.other.stop()
        await until(lambda: group.state == "backoff")
        failed, _ = await self.connect(self.p)
        self.assertEqual(await asyncio.wait_for(failed.read(), 1), b"")

    async def test_tls_rotation_blocks_until_explicit_revalidation(self):
        certificates(self.root)
        ctx = server_context(self.root)
        await self.origin.start(ctx)
        await self.other.start(ctx)
        cfg = managed(self.p, self.origin.port, self.other.port, tls=True)
        engine = await self.run_engine(cfg)
        group = engine.groups[0]
        await until(lambda: group.ready)
        await self.origin.stop()
        await self.origin.start(server_context(self.root, "wrong"))
        await until(lambda: group.state == "blocked")
        self.assertEqual(group.reason, "certificate")
        count = len(group.history)
        engine.network_changed()
        await asyncio.sleep(0.35)
        self.assertEqual(count, len(group.history))
        self.assertEqual(self.other.accepted, 0)
        self.assertNotIn("127.0.0.1", json.dumps(engine.status()))
        await engine.stop()
        await self.origin.stop()
        await self.origin.start(ctx)
        async with Engine(self.config(cfg)) as fixed:
            await until(lambda: fixed.groups[0].ready)
            await exchange(self.p)

    async def test_network_handover_and_dns_refresh(self):
        await self.origin.start()
        cfg = managed(self.p, self.origin.port)
        engine = await self.run_engine(cfg)
        group = engine.groups[0]
        await until(lambda: group.ready)
        engine.network_changed(False)
        await until(lambda: group.state == "waiting")
        count = self.origin.accepted
        await asyncio.sleep(0.25)
        self.assertEqual(count, self.origin.accepted)
        engine.network_changed(True)
        await until(lambda: group.ready)
        await exchange(self.p)
        await engine.stop()
        cfg = cfg.replace(f'127.0.0.1:{self.origin.port}', f'owned.invalid:{self.origin.port}')
        network = patch("esim_loop_end.network.snapshot", return_value=NetworkState(True, b"lab"))
        network.start()
        self.addCleanup(network.stop)
        with patch("esim_loop_end.recovery.resolve", side_effect=socket.gaierror()):
            failed = await self.run_engine(cfg)
            await until(lambda: failed.groups[0].reason == "dns")
        with patch("esim_loop_end.recovery.resolve") as lookup:
            from esim_loop_end.policy import Endpoint
            lookup.return_value = [Endpoint("127.0.0.1", self.origin.port)]
            failed.network_changed()
            await until(lambda: failed.groups[0].ready)
            self.assertGreater(lookup.await_count, 0)
            await failed.stop()

    async def test_stale_success_cannot_publish(self):
        await self.origin.start()
        engine = await self.run_engine(managed(self.p, self.origin.port))
        group = engine.groups[0]
        await until(lambda: group.ready)
        started = asyncio.Event()

        async def stale(index):
            started.set()
            try:
                await asyncio.sleep(10)
            except asyncio.CancelledError:
                return 123

        with patch.object(group, "check", stale):
            await asyncio.wait_for(started.wait(), 1)
            engine.network_changed(False)
            await until(lambda: group.state == "waiting")
            self.assertFalse(group.ready)
            self.assertNotEqual(group.latency_ms, 123)
        engine.network_changed(True)
        await until(lambda: group.ready)

    async def test_one_attempt_and_stop_during_backoff(self):
        cfg = managed(self.p, self.origin.port).replace("attempts=20", "attempts=1")
        engine = await self.run_engine(cfg)
        group = engine.groups[0]
        await until(lambda: group.reason == "budget")
        for _ in range(15):
            engine.network_changed()
            await asyncio.sleep(0.005)
        self.assertEqual(len(group.budget.times), 1)
        await asyncio.wait_for(engine.stop(), 1)
        await self.origin.start()
        await asyncio.sleep(0.2)
        self.assertEqual(self.origin.accepted, 0)
        self.assertEqual(group.state, "stopped")
        self.assertTrue(group.worker.done())

    async def test_stop_mid_check(self):
        await self.origin.start()
        self.origin.silent = True
        engine = await self.run_engine(managed(self.p, self.origin.port))
        group = engine.groups[0]
        await until(lambda: self.origin.accepted == 1)
        await asyncio.wait_for(engine.stop(), 1)
        self.assertFalse(group.ready)
        self.assertTrue(group.worker.done())
        self.assertIsNone(group.attempt)

    async def test_configuration_guardrails(self):
        cfg = managed(self.p, self.origin.port)
        for invalid in [
            cfg.replace('recover=true', 'recover=false'),
            cfg.replace('timeout=0.30', 'timeout=nan'),
            cfg.replace('attempts=20', 'attempts=0'),
            cfg + 'backup_targets=["169.254.169.254:80"]',
            cfg + f'backup_targets=["127.0.0.1:{self.p}"]',
            cfg + 'backup_routes=["unknown"]',
        ]:
            with self.assertRaises(ConfigError):
                self.config(invalid)

    async def test_http_probe_rejects_bad_status(self):
        async def origin(reader, writer):
            request = await reader.readuntil(b"\r\n\r\n")
            self.assertTrue(request.startswith(b"HEAD / HTTP/1.1"))
            writer.write(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n")
            await close(writer)

        dest = await self.serve(origin)
        engine = await self.run_engine(managed(self.p, dest, check="http"))
        await until(lambda: engine.groups[0].state == "blocked")
        self.assertEqual(engine.groups[0].reason, "policy")

    async def test_cooldown_after_every_target_fails(self):
        cfg = managed(self.p, self.origin.port, self.other.port)
        cfg = cfg.replace("fail_after=2", "fail_after=1").replace("cooldown=0.30", "cooldown=0.8")
        engine = await self.run_engine(cfg)
        group = engine.groups[0]
        await until(lambda: group.index == 1)
        deadline = group.primary_at
        await until(lambda: group.index == 0)
        await self.origin.start()
        engine.network_changed()
        await asyncio.sleep(0.15)
        self.assertLess(time.monotonic(), deadline)
        self.assertEqual(self.origin.accepted, 0)
        await until(lambda: group.ready)
        self.assertGreaterEqual(time.monotonic(), deadline)
        await exchange(self.p)
        await until(lambda: group.failures == 0)

    async def test_automatic_address_refresh(self):
        await self.origin.start()
        endpoint = f"127.0.0.1:{self.origin.port}"
        cfg = managed(self.p, self.origin.port).replace(endpoint, f"owned.invalid:{self.origin.port}")
        cfg = cfg.replace("[recovery]", "[recovery]\npoll_interval=0.05\ndebounce=0.05")
        from esim_loop_end.policy import Endpoint
        with patch("esim_loop_end.network.snapshot") as sample, patch("esim_loop_end.recovery.resolve") as lookup:
            sample.return_value = NetworkState(True, b"first")
            lookup.return_value = [Endpoint("127.0.0.1", self.origin.port)]
            engine = await self.run_engine(cfg)
            group = engine.groups[0]
            await until(lambda: group.ready and sample.call_count > 1)
            sample.return_value = NetworkState(False, b"offline")
            await until(lambda: group.state == "waiting")
            before = lookup.await_count
            await asyncio.sleep(0.2)
            self.assertEqual(lookup.await_count, before)
            sample.return_value = NetworkState(True, b"reassigned")
            await until(lambda: group.ready)
            self.assertGreater(lookup.await_count, before)
            await exchange(self.p)
            await engine.stop()

    @unittest.skipUnless(sys.platform.startswith("linux"), "Linux notification socket")
    async def test_watchdog_notifications_when_route_down(self):
        engine = await self.run_engine(managed(self.p, self.origin.port))
        await until(lambda: engine.groups[0].state == "backoff")
        path = str(self.root / "notify")
        stop = asyncio.Event()
        try:
            local = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        except PermissionError:
            self.skipTest("OS sandbox disallows Unix datagram sockets")
        with local, patch.dict(os.environ, NOTIFY_SOCKET=path):
            local.bind(path)
            local.setblocking(False)

            async def receive():
                return await asyncio.wait_for(asyncio.get_running_loop().sock_recv(local, 256), 2)

            worker = asyncio.create_task(keep_alive(engine, stop))
            try:
                self.assertEqual(await receive(), b"READY=1")
                self.assertEqual(await receive(), b"WATCHDOG=1\nSTATUS=Routes unavailable")
            finally:
                stop.set()
                await worker
            self.assertEqual(await receive(), b"STOPPING=1")

    def test_notification_encoding_and_restricted_host(self):
        with (
            patch.dict(os.environ, NOTIFY_SOCKET="@lab"),
            patch("sys.platform", "linux"),
            patch("esim_loop_end.watchdog.socket.socket") as factory,
        ):
            notify("WATCHDOG=1")
            sender = factory.return_value.__enter__.return_value
            sender.sendto.assert_called_once_with(b"WATCHDOG=1", "\0lab")
            factory.side_effect = PermissionError()
            notify("STOPPING=1")

    async def test_network_change_expires_udp_flow(self):
        p = port(udp=True)
        server = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        client = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        with server, client:
            server.bind(("127.0.0.1", 0))
            server.setblocking(False)
            client.setblocking(False)
            engine = await self.run_engine(f"""
[[listeners]]
name="udp-lab"
mode="udp"
bind="127.0.0.1:{p}"
target="127.0.0.1:{server.getsockname()[1]}"
""")
            loop = asyncio.get_running_loop()
            for item in (b"initial", b"fresh"):
                await loop.sock_sendto(client, item, ("127.0.0.1", p))
                data, addr = await asyncio.wait_for(loop.sock_recvfrom(server, 64), 2)
                self.assertEqual(data, item)
                await loop.sock_sendto(server, item, addr)
                self.assertEqual(await asyncio.wait_for(loop.sock_recv(client, 64), 2), item)
                self.assertEqual(engine.udp_count, 1)
                engine.network_changed()
                self.assertEqual(engine.udp_count, 0)
                self.assertFalse(engine.hubs[0].flows)
