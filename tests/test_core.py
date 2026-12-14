import asyncio
import os
import socket
from unittest.mock import patch

from esim_loop_end import ConfigError, Engine
from esim_loop_end.engine import Session
from esim_loop_end.policy import Denied, Endpoint, resolve
from esim_loop_end.relay import close

from .support import Lab, echo, port


def tcp(local, remote, host="127.0.0.1", name="tcp"):
    return f"""
[[listeners]]
name = "{name}"
mode = "tcp"
bind = "127.0.0.1:{local}"
target = "{host}:{remote}"
"""


class Core(Lab):
    async def test_two_listeners_counters_and_rebind(self):
        a, b = port(), port()
        config = self.config(tcp(a, self.target) + tcp(b, self.target, name="second"))
        engine = Engine(config)
        async with engine:
            async def exchange(local):
                r, w = await self.connect(local)
                data = os.urandom(180000)
                w.write(data)
                await w.drain()
                w.write_eof()
                self.assertEqual(await asyncio.wait_for(r.read(), 3), data)
                await close(w)

            await asyncio.gather(exchange(a), exchange(b))
            with self.assertRaises(OSError):
                await Engine(config).start()
        self.assertEqual(len(engine.tasks), 0)
        for stats in engine.stats.values():
            self.assertEqual((stats.uploaded, stats.downloaded), (180000, 180000))
        async with engine:
            await exchange(b)

    async def test_duplicate_and_invalid_settings(self):
        a = tcp(port(), self.target)
        for bad in [a + a.replace('name = "tcp"', 'name = "second"'),
                    a.replace("127.0.0.1", "0.0.0.0"),
                    a + "typo=1", "revision=true\n" + a,
                    a + 'route="absent"', tcp(port(), 80, "169.254.169.254")]:
            with self.subTest(), self.assertRaises(ConfigError):
                self.config(bad)
        target = Endpoint("127.0.0.1", self.target)
        with self.assertRaises(Denied):
            await resolve(target, frozenset(), frozenset())

    async def test_start_rollback(self):
        a = port()
        with self.assertRaises(OSError):
            await Engine(self.config(tcp(a, self.target + 1) + tcp(
                self.target, self.target + 1, name="busy"))).start()
        async with Engine(self.config(tcp(a, self.target))) as engine:
            self.assertTrue(engine.running)

    async def test_cancel_before_session_start_releases_capacity(self):
        p = port()
        engine = await self.run_engine("[limits]\nhandshakes=1\n" + tcp(p, self.target))
        track = engine.track

        def cancel_immediately(listener, task):
            track(listener, task)
            task.cancel()

        with patch.object(engine, "track", cancel_immediately):
            reader, writer = await self.connect(p)
            self.assertEqual(await asyncio.wait_for(reader.read(1), 2), b"")
            await close(writer)
        self.assertFalse(engine.tasks)
        self.assertEqual(engine.opening, 0)
        reader, writer = await self.connect(p)
        writer.write(b"next")
        self.assertEqual(await asyncio.wait_for(reader.readexactly(4), 2), b"next")
        await close(writer)
        await asyncio.wait_for(engine.stop(), 3)
        self.assertEqual(engine.opening, 0)

    async def test_cancel_at_cleanup_closes_both_streams(self):
        p = port()
        engine = await self.run_engine(tcp(p, self.target))
        started = asyncio.get_running_loop().create_future()

        async def finish(session):
            session.promote()
            task = asyncio.current_task()
            started.set_result((task, session.client[1], session.upstream[1]))
            asyncio.get_running_loop().call_soon(task.cancel)

        with patch.object(Session, "forward", finish):
            reader, writer = await self.connect(p)
            task, downstream, upstream = await asyncio.wait_for(started, 2)
            try:
                await asyncio.wait_for(asyncio.gather(task, return_exceptions=True), 2)
                self.assertTrue(task.cancelled())
                self.assertTrue(downstream.is_closing())
                self.assertTrue(upstream.is_closing())
                self.assertEqual(await asyncio.wait_for(reader.read(1), 2), b"")
            finally:
                downstream.close()
                upstream.close()
                await close(writer)
        await asyncio.wait_for(engine.stop(), 3)

    async def test_admission_and_forced_shutdown(self):
        p = port()
        engine = await self.run_engine(
            "[limits]\nclients=1\ndrain_timeout=1\n" + tcp(p, self.target)
        )
        r, w = await self.connect(p)
        w.write(b"start")
        self.assertEqual(await asyncio.wait_for(r.readexactly(5), 2), b"start")
        denied, _ = await self.connect(p)
        self.assertEqual(await asyncio.wait_for(denied.read(), 2), b"")
        self.assertEqual(engine.stats["tcp"].rejected, 1)
        await asyncio.wait_for(engine.stop(), 3)
        self.assertEqual(await r.read(), b"")
        self.assertFalse(engine.tasks)

    async def test_ipv6(self):
        if not socket.has_ipv6:
            self.skipTest("no IPv6")
        target = await self.serve(echo, "::1")
        local = port("::1")
        await self.run_engine(tcp(local, target).replace("127.0.0.1", "[::1]"))
        reader, writer = await self.connect(local, "::1")
        writer.write(b"6")
        self.assertEqual(await asyncio.wait_for(reader.readexactly(1), 2), b"6")
